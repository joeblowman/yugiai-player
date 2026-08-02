from __future__ import annotations

import os
import sys
import importlib
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from common.logging import report_bootstrap_failure

cli_main = importlib.import_module("cli.main")

_HOST_BINARY_ENV = "YUGIAI_EDOPRO_BINARY"
_OUTPUT_DIR_ENV = "YUGIAI_OUTPUT_DIR"
_LOG_FILE_ENV = "YUGIAI_LOG_FILE"
_RUNTIME_DIR_ENV = "YUGIAI_RUNTIME_DIR"
_LOG_FILE_NAME = "yugiai-player.log"
_APP_DIR_NAME = "yugiai-player"
_RUNTIME_DLL_NAME = "ocgcore.dll"
_LOG_STREAM: TextIO | None = None


def _is_frozen_runtime() -> bool:
    return bool(getattr(sys, "frozen", False))


def _resolve_executable_dir() -> Path:
    return Path(sys.executable).resolve().parent


def _resolve_runtime_dir(executable_dir: Path) -> Path:
    runtime_root = getattr(sys, "_MEIPASS", None)
    if runtime_root:
        return Path(runtime_root).resolve()
    return executable_dir


def _resolve_output_dir(executable_dir: Path) -> Path:
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data).expanduser().resolve() / _APP_DIR_NAME

    app_data = os.getenv("APPDATA")
    if app_data:
        return Path(app_data).expanduser().resolve() / _APP_DIR_NAME

    xdg_state_home = os.getenv("XDG_STATE_HOME")
    if xdg_state_home:
        return Path(xdg_state_home).expanduser().resolve() / _APP_DIR_NAME

    return executable_dir / ".output"


def _candidate_host_binaries(executable_dir: Path, runtime_dir: Path) -> tuple[Path, ...]:
    return (
        executable_dir / "ygopro.exe",
        executable_dir / "ygopro",
        executable_dir / "ProjectIgnis" / "ygopro.exe",
        executable_dir / "ProjectIgnis" / "ygopro",
        runtime_dir / "ygopro.exe",
        runtime_dir / "ygopro",
        runtime_dir / "ProjectIgnis" / "ygopro.exe",
        runtime_dir / "ProjectIgnis" / "ygopro",
    )


def _candidate_runtime_dlls(executable_dir: Path, runtime_dir: Path) -> tuple[Path, ...]:
    return (
        executable_dir / _RUNTIME_DLL_NAME,
        executable_dir / "ProjectIgnis" / _RUNTIME_DLL_NAME,
        runtime_dir / _RUNTIME_DLL_NAME,
        runtime_dir / "ProjectIgnis" / _RUNTIME_DLL_NAME,
    )


def _candidate_packaged_deck_paths(
    selection: str,
    executable_dir: Path,
    runtime_dir: Path,
) -> tuple[Path, ...]:
    raw = Path(selection)
    roots = (
        executable_dir,
        executable_dir / "ProjectIgnis",
        runtime_dir,
        runtime_dir / "ProjectIgnis",
    )
    candidates: list[Path] = []
    if raw.suffix:
        for root in roots:
            candidates.append(root / "deck" / raw.name)
            candidates.append(root / raw)
        return tuple(candidates)

    deck_file = f"{selection}.ydk"
    for root in roots:
        candidates.append(root / "deck" / deck_file)
    return tuple(candidates)


def _maybe_set_host_binary_override(executable_dir: Path, runtime_dir: Path) -> None:
    if os.getenv(_HOST_BINARY_ENV):
        return

    for candidate in _candidate_host_binaries(executable_dir, runtime_dir):
        if candidate.is_file():
            os.environ[_HOST_BINARY_ENV] = str(candidate)
            return


def _redirect_standard_streams(log_file: Path) -> None:
    global _LOG_STREAM

    if _LOG_STREAM is not None:
        return

    log_file.parent.mkdir(parents=True, exist_ok=True)
    _LOG_STREAM = log_file.open("a", encoding="utf-8", buffering=1)
    sys.stdout = _LOG_STREAM
    sys.stderr = _LOG_STREAM


def _prepare_frozen_runtime() -> None:
    executable_dir = _resolve_executable_dir()
    runtime_dir = _resolve_runtime_dir(executable_dir)
    output_dir = _resolve_output_dir(executable_dir)
    log_file = output_dir / "logs" / _LOG_FILE_NAME

    output_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault(_OUTPUT_DIR_ENV, str(output_dir))
    os.environ.setdefault(_LOG_FILE_ENV, str(log_file))
    os.environ.setdefault(_RUNTIME_DIR_ENV, str(runtime_dir))
    _maybe_set_host_binary_override(executable_dir, runtime_dir)
    os.chdir(executable_dir)
    _redirect_standard_streams(log_file)


def _parse_launch_arguments(argv: Sequence[str] | None) -> dict[str, str]:
    values: dict[str, str] = {}
    if argv is None:
        return values
    for argument in argv:
        key, separator, value = argument.partition("=")
        if separator:
            values[key] = value
    return values


def _resolve_explicit_deck_path(values: dict[str, str]) -> Path | None:
    for key in ("DeckFile", "Deck"):
        deck_value = values.get(key, "").strip()
        if not deck_value:
            continue
        path = Path(deck_value).expanduser()
        is_explicit_path = path.is_absolute() or "/" in deck_value or "\\" in deck_value
        if is_explicit_path:
            return path
    return None


def _has_packaged_host_binary(executable_dir: Path, runtime_dir: Path) -> bool:
    override = os.getenv(_HOST_BINARY_ENV)
    if override and Path(override).expanduser().is_file():
        return True
    return any(candidate.is_file() for candidate in _candidate_host_binaries(executable_dir, runtime_dir))


def _validate_frozen_launch_inputs(argv: Sequence[str] | None) -> None:
    values = _parse_launch_arguments(argv)
    executable_dir = _resolve_executable_dir()
    runtime_dir = _resolve_runtime_dir(executable_dir)

    host_value = values.get("Host", "").strip().casefold()
    if host_value == "self" and not _has_packaged_host_binary(executable_dir, runtime_dir):
        expected = ", ".join(str(path) for path in _candidate_host_binaries(executable_dir, runtime_dir))
        raise FileNotFoundError(
            "missing bundled ygopro.exe for self-host startup in frozen layout; "
            f"set {_HOST_BINARY_ENV} or include ygopro.exe next to the bundle (looked in: {expected})"
        )

    if host_value == "self" and not any(candidate.is_file() for candidate in _candidate_runtime_dlls(executable_dir, runtime_dir)):
        expected = ", ".join(str(path) for path in _candidate_runtime_dlls(executable_dir, runtime_dir))
        raise FileNotFoundError(
            "missing bundled DLLs required by frozen self-host runtime; "
            f"expected {_RUNTIME_DLL_NAME} near ygopro.exe (looked in: {expected})"
        )

    deck_path = _resolve_explicit_deck_path(values)
    if deck_path is not None and not deck_path.is_file():
        raise FileNotFoundError(
            "invalid deck path provided by launcher; "
            f"expected an existing .ydk file, got: {deck_path}"
        )

    if host_value == "self" and deck_path is None:
        deck_selection = values.get("DeckFile", values.get("Deck", "")).strip()
        if deck_selection:
            candidates = _candidate_packaged_deck_paths(deck_selection, executable_dir, runtime_dir)
            if not any(candidate.is_file() for candidate in candidates):
                expected = ", ".join(str(path) for path in candidates)
                raise FileNotFoundError(
                    "missing deck/runtime data in frozen layout for self-host startup; "
                    f"unable to locate bundled deck '{deck_selection}' (looked in: {expected})"
                )


def main(argv: Sequence[str] | None = None) -> int:
    is_frozen = _is_frozen_runtime()
    if is_frozen:
        try:
            _prepare_frozen_runtime()
            _validate_frozen_launch_inputs(argv)
        except Exception as error:
            report_bootstrap_failure("unable to initialize frozen runtime", error=error)
            return 1
    try:
        return cli_main.run(argv)
    except KeyboardInterrupt:
        return 130
    except SystemExit:
        raise
    except Exception as error:
        if is_frozen:
            report_bootstrap_failure("runtime startup crashed before client loop became ready", error=error)
            return 1
        raise


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))