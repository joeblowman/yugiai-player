from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from queue import Empty, Queue

from cli.bot_loop import LobbyHandshakeOutcome, initiate_lobby_handshake
from config import is_packaged_runtime, resolve_output_dir, resolve_runtime_dir
from engine.binding import EngineBinding
from models.room_connection_info import RoomConnectionInfo
from models.room_host_config import RoomHostConfig
from protocol.client import ProtocolClient
from protocol.session import ProtocolSession

_HOST_HEADLESS_FLAG = "--host-headless"
_HOST_BINARY_ENV = "YUGIAI_EDOPRO_BINARY"
_DEFAULT_SOCKET_TIMEOUT_SECONDS = 10.0
_DEFAULT_TERMINATION_POLL_SECONDS = 0.1
_ALLOWED_LIFECYCLE_EVENTS = frozenset(
    {
        "ROOM_STARTED",
        "CLIENT_JOINED",
        "DUEL_STARTED",
        "DUEL_ENDED",
        "ROOM_CLOSED",
        "ERROR",
    }
)
_TERMINAL_DUEL_STATUSES = frozenset(
    {
        "ENDED_WIN",
        "ENDED_LOSS",
        "ENDED_DRAW",
        "ABORTED",
    }
)

logger = logging.getLogger(__name__)


class HostLaunchError(RuntimeError):
    pass


@dataclass(slots=True)
class LifecycleEvent:
    event: str
    detail: dict[str, object]


@dataclass(slots=True)
class _RunningHostProcess:
    process: subprocess.Popen[str]
    stderr_lines: list[str]


@dataclass(slots=True)
class _HostLifecycleRuntime:
    process: subprocess.Popen[str]
    stdout_queue: Queue[str | None]
    stderr_lines: list[str]
    room_started_port: int | None = None
    room_closed_reason: str | None = None
    duel_ended_seen: bool = False
    terminal_error: str | None = None
    stream_exhausted: bool = False
    done_event: threading.Event = field(default_factory=threading.Event)
    monitor_thread: threading.Thread | None = None


_RUNTIME_LOCK = threading.Lock()
_ACTIVE_SELF_HOST_RUNTIMES: dict[int, _HostLifecycleRuntime] = {}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yugiai-player-host",
        description="Launch the headless yugiai-player room host.",
    )
    parser.add_argument("--host", required=True, help="Bind address for the room host")
    parser.add_argument("--port", required=True, help="Port for the room host")
    parser.add_argument("--room-name", required=True, help="Display name for the hosted room")
    parser.add_argument(
        "--protocol-version",
        required=True,
        help="Protocol version used by the hosted room",
    )
    parser.add_argument(
        "--room-password",
        default="",
        help="Optional password for the hosted room",
    )
    return parser


def _parse_integer(parser: argparse.ArgumentParser, key: str, value: str) -> int:
    try:
        return int(value)
    except ValueError:
        parser.error(f"{key} must be an integer")


def _workspace_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _iter_packaged_projectignis_roots() -> tuple[Path, ...]:
    roots: list[Path] = []
    candidate_bases = [
        resolve_runtime_dir(),
        resolve_output_dir(),
        Path(sys.executable).resolve().parent,
    ]

    for base in candidate_bases:
        for ancestor in (base, *base.parents[:3]):
            if ancestor.name.casefold() == "projectignis":
                roots.append(ancestor)
            roots.append(ancestor / "ProjectIgnis")

    unique_roots: list[Path] = []
    seen: set[Path] = set()
    for candidate in roots:
        if candidate in seen:
            continue
        seen.add(candidate)
        unique_roots.append(candidate)
    return tuple(unique_roots)


def _packaged_binary_candidates() -> tuple[Path, ...]:
    candidates: list[Path] = []
    for root in _iter_packaged_projectignis_roots():
        candidates.append(root / "ygopro")
        candidates.append(root / "ygopro.exe")
    return tuple(candidates)


def _resolve_host_binary() -> Path:
    override = os.getenv(_HOST_BINARY_ENV)
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
        raise HostLaunchError(f"{_HOST_BINARY_ENV} points to a non-executable file: {candidate}")

    workspace_root = _workspace_root()
    candidates: list[Path] = []
    if is_packaged_runtime():
        candidates.extend(_packaged_binary_candidates())
    candidates.extend(
        (
            workspace_root / "ProjectIgnis" / "ygopro",
            workspace_root / "ProjectIgnis" / "ygopro.exe",
            workspace_root / "edopro-yugiai" / "build" / "ygopro",
            workspace_root / "edopro-yugiai" / "build" / "ygopro.exe",
            workspace_root / "edopro-yugiai" / "bin" / "ygopro",
            workspace_root / "edopro-yugiai" / "bin" / "ygopro.exe",
        )
    )
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate

    for executable_name in ("ygopro", "edopro-yugiai"):
        resolved = shutil.which(executable_name)
        if resolved:
            return Path(resolved)

    rendered_candidates = ", ".join(str(path) for path in candidates)
    raise HostLaunchError(
        "unable to locate bundled ygopro.exe for self-host startup; set "
        f"{_HOST_BINARY_ENV}, include ygopro.exe in the frozen ProjectIgnis layout, "
        f"or build ProjectIgnis/ygopro (searched: {rendered_candidates})"
    )


def _build_host_command(config: RoomHostConfig, host_binary: Path) -> list[str]:
    command = [
        str(host_binary),
        _HOST_HEADLESS_FLAG,
        f"Name={config.room_name}",
        f"Port={config.port}",
        f"Mode={config.mode}",
        f"BestOf={config.best_of}",
    ]
    if config.room_password:
        command.append(f"Password={config.room_password}")
    if config.config_file:
        command.append(f"ConfigFile={config.config_file}")
    return command


def _drain_stdout(stdout: object, output_queue: Queue[str | None]) -> None:
    assert hasattr(stdout, "__iter__")
    try:
        for line in stdout:
            output_queue.put(line)
    finally:
        output_queue.put(None)


def _drain_stderr(stderr: object, error_lines: list[str]) -> None:
    assert hasattr(stderr, "__iter__")
    try:
        for line in stderr:
            stripped = line.rstrip()
            if stripped:
                error_lines.append(stripped)
    finally:
        pass


def _parse_lifecycle_event(line: str) -> LifecycleEvent:
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as error:
        raise HostLaunchError(
            f"headless host emitted non-JSON output before ROOM_STARTED: {line!r}"
        ) from error

    if not isinstance(payload, dict):
        raise HostLaunchError("headless host emitted an invalid lifecycle event payload")

    event = payload.get("event")
    if not isinstance(event, str) or not event:
        raise HostLaunchError("headless host emitted a lifecycle event without an event name")
    if event not in _ALLOWED_LIFECYCLE_EVENTS:
        raise HostLaunchError(f"headless host emitted an unknown lifecycle event: {event}")

    detail = payload.get("detail", {})
    if not isinstance(detail, dict):
        detail = {}

    return LifecycleEvent(event=event, detail=detail)


def _format_stderr(stderr_lines: list[str]) -> str:
    if not stderr_lines:
        return ""
    return "; ".join(stderr_lines)


def _consume_process_stderr(process: subprocess.Popen[str]) -> str:
    if process.stderr is None:
        return ""
    if not hasattr(process.stderr, "read"):
        return ""
    try:
        remaining = process.stderr.read()
    except OSError:
        return ""
    if not remaining:
        return ""
    lines = [line.strip() for line in remaining.splitlines() if line.strip()]
    return _format_stderr(lines)


def _shutdown_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _wait_for_room_started(process: subprocess.Popen[str]) -> _HostLifecycleRuntime:
    assert process.stdout is not None
    assert process.stderr is not None

    stdout_queue: Queue[str | None] = Queue()
    stderr_lines: list[str] = []

    stdout_thread = threading.Thread(
        target=_drain_stdout,
        args=(process.stdout, stdout_queue),
        daemon=True,
    )
    stderr_thread = threading.Thread(
        target=_drain_stderr,
        args=(process.stderr, stderr_lines),
        daemon=True,
    )
    stdout_thread.start()
    stderr_thread.start()

    runtime = _HostLifecycleRuntime(
        process=process,
        stdout_queue=stdout_queue,
        stderr_lines=stderr_lines,
    )

    while True:
        try:
            line = stdout_queue.get(timeout=0.1)
        except Empty:
            if process.poll() is not None:
                stderr_thread.join(timeout=1)
                stderr_output = _format_stderr(stderr_lines)
                failure = (
                    "headless host exited before ROOM_STARTED with exit code "
                    f"{process.returncode}"
                )
                if stderr_output:
                    failure = f"{failure}: {stderr_output}"
                raise HostLaunchError(failure) from None
            continue

        if line is None:
            stderr_thread.join(timeout=1)
            stderr_output = _format_stderr(stderr_lines)
            if process.poll() is None:
                _shutdown_process(process)
            failure = (
                "headless host exited unexpectedly before ROOM_STARTED with exit code "
                f"{process.returncode}"
            )
            if stderr_output:
                failure = f"{failure}: {stderr_output}"
            raise HostLaunchError(failure)

        event = _parse_lifecycle_event(line.strip())
        logger.info("headless host lifecycle event: %s detail=%s", event.event, event.detail)
        if event.event == "ERROR":
            stderr_thread.join(timeout=1)
            reason = event.detail.get("reason")
            error_code = event.detail.get("code")
            failure = "headless host reported ERROR event before ROOM_STARTED"
            if isinstance(error_code, (str, int)) and not isinstance(error_code, bool):
                failure = f"{failure} (code={error_code})"
            if isinstance(reason, str) and reason.strip():
                failure = f"{failure}: {reason.strip()}"
            stderr_output = _format_stderr(stderr_lines)
            if stderr_output:
                failure = f"{failure}: {stderr_output}"
            _shutdown_process(process)
            raise HostLaunchError(failure)

        if event.event == "ROOM_STARTED":
            detail_port = event.detail.get("port")
            if not isinstance(detail_port, int) or isinstance(detail_port, bool):
                _shutdown_process(process)
                raise HostLaunchError("headless host reported ROOM_STARTED without a valid port")
            runtime.room_started_port = detail_port
            return runtime

        if event.event == "ROOM_CLOSED":
            reason = event.detail.get("reason")
            reason_text = reason.strip() if isinstance(reason, str) else "unknown"
            _shutdown_process(process)
            raise HostLaunchError(
                "headless host reported ROOM_CLOSED before ROOM_STARTED"
                f" (reason={reason_text})"
            )


def _monitor_lifecycle_after_room_started(runtime: _HostLifecycleRuntime) -> None:
    process = runtime.process

    while True:
        try:
            line = runtime.stdout_queue.get(timeout=0.1)
        except Empty:
            if process.poll() is not None:
                runtime.stream_exhausted = True
                runtime.done_event.set()
                return
            continue

        if line is None:
            runtime.stream_exhausted = True
            runtime.done_event.set()
            return

        try:
            event = _parse_lifecycle_event(line.strip())
        except HostLaunchError as error:
            runtime.terminal_error = str(error)
            runtime.done_event.set()
            return

        logger.info("headless host lifecycle event: %s detail=%s", event.event, event.detail)

        if event.event == "ROOM_STARTED":
            detail_port = event.detail.get("port")
            if not isinstance(detail_port, int) or isinstance(detail_port, bool):
                runtime.terminal_error = "headless host reported ROOM_STARTED without a valid port"
                runtime.done_event.set()
                return
            if runtime.room_started_port is not None and runtime.room_started_port != detail_port:
                runtime.terminal_error = (
                    "headless host reported conflicting ROOM_STARTED ports "
                    f"({runtime.room_started_port} != {detail_port})"
                )
                runtime.done_event.set()
                return
            runtime.room_started_port = detail_port
            continue

        if event.event == "ERROR":
            reason = event.detail.get("reason")
            error_code = event.detail.get("code")
            failure = "headless host reported ERROR lifecycle event"
            if isinstance(error_code, (str, int)) and not isinstance(error_code, bool):
                failure = f"{failure} (code={error_code})"
            if isinstance(reason, str) and reason.strip():
                failure = f"{failure}: {reason.strip()}"
            runtime.terminal_error = failure
            runtime.done_event.set()
            return

        if event.event == "DUEL_ENDED":
            runtime.duel_ended_seen = True

        if event.event == "ROOM_CLOSED":
            reason = event.detail.get("reason")
            runtime.room_closed_reason = reason.strip() if isinstance(reason, str) and reason.strip() else "unknown"
            runtime.done_event.set()
            return


def _register_runtime(session: ProtocolSession, runtime: _HostLifecycleRuntime) -> None:
    with _RUNTIME_LOCK:
        _ACTIVE_SELF_HOST_RUNTIMES[id(session)] = runtime


def _pop_runtime(session: ProtocolSession) -> _HostLifecycleRuntime | None:
    with _RUNTIME_LOCK:
        return _ACTIVE_SELF_HOST_RUNTIMES.pop(id(session), None)


def _get_runtime(session: ProtocolSession) -> _HostLifecycleRuntime | None:
    with _RUNTIME_LOCK:
        return _ACTIVE_SELF_HOST_RUNTIMES.get(id(session))


def _terminate_runtime_process(runtime: _HostLifecycleRuntime) -> None:
    _shutdown_process(runtime.process)
    if runtime.monitor_thread is not None and runtime.monitor_thread.is_alive():
        runtime.monitor_thread.join(timeout=1)


def wait_for_self_host_termination(
    session: ProtocolSession,
    *,
    poll_interval_seconds: float = _DEFAULT_TERMINATION_POLL_SECONDS,
) -> str:
    runtime = _get_runtime(session)
    if runtime is None:
        raise HostLaunchError("self-host lifecycle runtime is not active")

    while True:
        duel_status = session.duel_session.status.value
        if duel_status in _TERMINAL_DUEL_STATUSES:
            _terminate_runtime_process(runtime)
            return f"duel session ended with status {duel_status}"

        if runtime.terminal_error is not None:
            _terminate_runtime_process(runtime)
            raise HostLaunchError(runtime.terminal_error)

        if runtime.room_closed_reason is not None:
            _terminate_runtime_process(runtime)
            return f"room closed ({runtime.room_closed_reason})"

        if runtime.duel_ended_seen:
            _terminate_runtime_process(runtime)
            return "duel ended"

        if runtime.stream_exhausted:
            _terminate_runtime_process(runtime)
            exit_code = runtime.process.poll()
            stderr_output = _format_stderr(runtime.stderr_lines)
            failure = "headless host lifecycle stream ended before ROOM_CLOSED"
            if exit_code is not None:
                failure = f"{failure} (exit code {exit_code})"
            if stderr_output:
                failure = f"{failure}: {stderr_output}"
            raise HostLaunchError(failure)

        runtime.done_event.wait(timeout=poll_interval_seconds)


def shutdown_self_host_runtime(session: ProtocolSession) -> None:
    runtime = _pop_runtime(session)
    if runtime is None:
        return

    _shutdown_process(runtime.process)
    if runtime.monitor_thread is not None and runtime.monitor_thread.is_alive():
        runtime.monitor_thread.join(timeout=1)


def _start_host_process(config: RoomHostConfig) -> _RunningHostProcess:
    host_binary = _resolve_host_binary()
    command = _build_host_command(config, host_binary)

    try:
        process = subprocess.Popen(
            command,
            cwd=str(host_binary.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as error:
        command_preview = " ".join(command)
        raise HostLaunchError(
            "failed to start headless host process: "
            "unexpected subprocess startup error; "
            f"binary={host_binary} error={error} command={command_preview}. "
            "For frozen bundles, verify ygopro.exe and bundled DLLs (including ocgcore.dll) "
            "are present together in the packaged runtime layout."
        ) from error

    return _RunningHostProcess(process=process, stderr_lines=[])


def _normalize_room_started_port(config: RoomHostConfig, connection_info: RoomConnectionInfo) -> int:
    if connection_info.port != config.port:
        raise HostLaunchError(
            "self-host connection port does not match host launch port "
            f"({connection_info.port} != {config.port})"
        )
    return config.port


def launch_host_and_connect(
    config: RoomHostConfig,
    connection_info: RoomConnectionInfo,
    *,
    timeout_seconds: float = _DEFAULT_SOCKET_TIMEOUT_SECONDS,
    client_factory: type[ProtocolClient] = ProtocolClient,
    engine_factory: type[EngineBinding] = EngineBinding,
    session_factory: type[ProtocolSession] = ProtocolSession,
) -> LobbyHandshakeOutcome:
    running_host = _start_host_process(config)
    process = running_host.process

    try:
        runtime = _wait_for_room_started(process)
    except HostLaunchError:
        _shutdown_process(process)
        raise

    exit_code = process.poll()
    if exit_code is not None:
        stderr_output = _consume_process_stderr(process)
        failure = (
            "headless host exited unexpectedly after ROOM_STARTED with exit code "
            f"{exit_code}"
        )
        if stderr_output:
            failure = f"{failure}: {stderr_output}"
        raise HostLaunchError(failure)

    port = _normalize_room_started_port(config, connection_info)
    hosted_connection = replace(connection_info, port=port)

    logger.info("headless host started; connecting bot to %s:%s", hosted_connection.host, port)

    outcome = initiate_lobby_handshake(
        hosted_connection,
        timeout_seconds=timeout_seconds,
        client_factory=client_factory,
        engine_factory=engine_factory,
        session_factory=session_factory,
    )
    if not outcome.succeeded:
        _shutdown_process(process)
        reason = outcome.failure_reason or "unknown lobby handshake failure"
        exit_code = process.poll()
        if exit_code is not None:
            stderr_output = _consume_process_stderr(process)
            failure = (
                "headless host exited unexpectedly while joining self-hosted room "
                f"with exit code {exit_code}: {reason}"
            )
            if stderr_output:
                failure = f"{failure}: {stderr_output}"
            raise HostLaunchError(failure)
        raise HostLaunchError(f"self-hosted lobby handshake failed while host is running: {reason}")

    runtime.monitor_thread = threading.Thread(
        target=_monitor_lifecycle_after_room_started,
        args=(runtime,),
        daemon=True,
    )
    runtime.monitor_thread.start()
    _register_runtime(outcome.session, runtime)

    return outcome


def parse_host_config(argv: Sequence[str] | None = None) -> RoomHostConfig:
    parser = build_parser()
    namespace = parser.parse_args(list(argv) if argv is not None else None)

    host = namespace.host.strip()
    room_name = namespace.room_name.strip()
    if not host:
        parser.error("--host is required and cannot be empty")
    if not room_name:
        parser.error("--room-name is required and cannot be empty")

    port = _parse_integer(parser, "--port", namespace.port)
    if not 1 <= port <= 65535:
        parser.error("--port must be between 1 and 65535")

    protocol_version = _parse_integer(parser, "--protocol-version", namespace.protocol_version)
    if protocol_version < 0:
        parser.error("--protocol-version must be a non-negative integer")

    return RoomHostConfig(
        host=host,
        port=port,
        room_name=room_name,
        room_password=namespace.room_password,
        protocol_version=protocol_version,
    )


def launch_host_process(config: RoomHostConfig) -> int:
    running_host = _start_host_process(config)
    process = running_host.process

    try:
        _wait_for_room_started(process)
    except HostLaunchError:
        _shutdown_process(process)
        raise

    return 0


def run(argv: Sequence[str] | None = None) -> int:
    config = parse_host_config(argv)
    try:
        return launch_host_process(config)
    except HostLaunchError as error:
        print(error, file=sys.stderr)
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return run(argv)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))