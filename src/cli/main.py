from __future__ import annotations

import argparse
import os
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

from cli.bot_loop import initiate_lobby_handshake
from cli import host_launcher
from common.logging import configure_logging
from config import AppConfig, is_packaged_runtime, resolve_output_dir, resolve_runtime_dir
from engine.binding import EngineBinding
from models.room_connection_info import RoomConnectionInfo
from models.room_host_config import RoomHostConfig
from protocol.client import ProtocolClient
from protocol.session import ProtocolSession

_REQUIRED_ARGUMENTS = ("Host", "Port", "HostInfo", "Version", "name")
_DECK_ARGUMENTS = ("Deck", "DeckFile")
_CANONICAL_ARGUMENTS = {
    "host": "Host",
    "port": "Port",
    "hostinfo": "HostInfo",
    "version": "Version",
    "deck": "Deck",
    "deckfile": "DeckFile",
    "hand": "Hand",
    "chat": "Chat",
    "password": "Password",
    "mode": "Mode",
    "bestof": "BestOf",
    "configfile": "ConfigFile",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yugiai-player",
        description="Connect the yugiai-player bot to an EDOPro duel room.",
    )
    parser.add_argument(
        "launch_arguments",
        metavar="Key=Value",
        nargs="*",
        help=(
            "WindBot-style connection argument (required: Host, Port, HostInfo, "
            "Version, name, and Deck or DeckFile)"
        ),
    )
    return parser


def _parse_integer(parser: argparse.ArgumentParser, key: str, value: str) -> int:
    try:
        return int(value)
    except ValueError:
        parser.error(f"{key} must be an integer")


def _parse_launch_arguments(
    parser: argparse.ArgumentParser, launch_arguments: Sequence[str]
) -> dict[str, str]:
    values: dict[str, str] = {}
    for argument in launch_arguments:
        key, separator, value = argument.partition("=")
        if key == "Name":
            canonical_key = "Name"
        elif key == "name":
            canonical_key = "name"
        else:
            canonical_key = _CANONICAL_ARGUMENTS.get(key.casefold())
        if not separator or canonical_key is None:
            parser.error(
                f"invalid launch argument {argument!r}; expected a supported WindBot Key=Value"
            )
        if canonical_key in values:
            parser.error(f"{canonical_key} was provided more than once")
        values[canonical_key] = value
    return values


def _build_self_host_config(
    parser: argparse.ArgumentParser,
    values: dict[str, str],
) -> RoomHostConfig:
    required = ("Port", "Name", "Version")
    missing = [key for key in required if key not in values]
    if missing:
        parser.error(f"missing required argument(s): {', '.join(missing)}")

    port = _parse_integer(parser, "Port", values["Port"])
    if not 1 <= port <= 65535:
        parser.error("Port must be between 1 and 65535")

    protocol_version = _parse_integer(parser, "Version", values["Version"])
    if protocol_version < 0:
        parser.error("Version must be a non-negative integer")

    try:
        return RoomHostConfig(
            host="127.0.0.1",
            port=port,
            room_name=values["Name"],
            room_password=values.get("Password", ""),
            protocol_version=protocol_version,
            mode=values.get("Mode", "single"),
            best_of=_parse_integer(parser, "BestOf", values["BestOf"]) if "BestOf" in values else 1,
            config_file=values.get("ConfigFile"),
        )
    except ValueError as error:
        parser.error(str(error))


def parse_connection_info(argv: Sequence[str] | None = None) -> RoomConnectionInfo:
    """Parse WindBot-style launch arguments into validated room connection data."""
    parser = build_parser()
    namespace = parser.parse_args(list(argv) if argv is not None else None)
    values = _parse_launch_arguments(parser, namespace.launch_arguments)
    values = _normalize_packaged_deck_value(values)

    return _build_connection_info_from_values(parser, values)


def _build_connection_info_from_values(
    parser: argparse.ArgumentParser,
    values: dict[str, str],
) -> RoomConnectionInfo:
    missing = [key for key in _REQUIRED_ARGUMENTS if key not in values]
    if not any(key in values for key in _DECK_ARGUMENTS):
        missing.append("Deck or DeckFile")
    if missing:
        missing_names = ", ".join(missing)
        parser.error(f"missing required argument(s): {missing_names}")

    for key in ("Host", "name"):
        if not values[key].strip():
            parser.error(f"{key} is required and cannot be empty")

    if "Deck" in values and "DeckFile" in values:
        parser.error("provide only one of Deck or DeckFile")
    deck_key = next(key for key in _DECK_ARGUMENTS if key in values)
    if not values[deck_key].strip():
        parser.error(f"{deck_key} is required and cannot be empty")

    port = _parse_integer(parser, "Port", values["Port"])
    if not 1 <= port <= 65535:
        parser.error("Port must be between 1 and 65535")

    protocol_version = _parse_integer(parser, "Version", values["Version"])
    if protocol_version < 0:
        parser.error("Version must be a non-negative integer")

    if "Hand" in values:
        _parse_integer(parser, "Hand", values["Hand"])
    if "Chat" in values and values["Chat"].casefold() not in {"0", "1", "false", "true"}:
        parser.error("Chat must be 0, 1, false, or true")

    return RoomConnectionInfo(
        host=values["Host"].strip(),
        port=port,
        room_password=values["HostInfo"],
        protocol_version=protocol_version,
        display_name=values["name"].strip(),
        deck_selection=values[deck_key].strip(),
    )


def _build_self_host_connection_info(
    parser: argparse.ArgumentParser,
    values: dict[str, str],
) -> RoomConnectionInfo:
    connect_values = dict(values)
    connect_values["Host"] = "127.0.0.1"
    connect_values["HostInfo"] = values.get("Password", "")
    return _build_connection_info_from_values(parser, connect_values)


def _iter_packaged_projectignis_roots() -> tuple[Path, ...]:
    roots: list[Path] = []
    runtime_dir = resolve_runtime_dir()
    output_dir = resolve_output_dir()
    candidate_bases = [
        runtime_dir,
        output_dir,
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


def _candidate_staged_deck_paths(selection: str) -> tuple[Path, ...]:
    raw = Path(selection)
    candidates: list[Path] = []
    for root in _iter_packaged_projectignis_roots():
        if raw.suffix:
            candidates.append(root / "deck" / raw.name)
            candidates.append(root / raw)
        else:
            candidates.append(root / "deck" / f"{selection}.ydk")
    return tuple(candidates)


def _normalize_packaged_deck_value(values: dict[str, str]) -> dict[str, str]:
    if not is_packaged_runtime():
        return values

    deck_key = next((key for key in _DECK_ARGUMENTS if key in values), None)
    if deck_key is None:
        return values

    selection = values[deck_key].strip()
    if not selection:
        return values

    if Path(selection).is_absolute():
        return values

    for candidate in _candidate_staged_deck_paths(selection):
        if candidate.is_file():
            values[deck_key] = str(candidate.resolve())
            break
    return values


def parse_args(argv: Sequence[str] | None = None) -> RoomConnectionInfo:
    """Backward-compatible parser entry point returning connection information."""
    return parse_connection_info(argv)


def _load_config() -> AppConfig:
    defaults = AppConfig()
    environment = {
        "YUGIAI_ROOM_HOST": defaults.room_host,
        "YUGIAI_ROOM_PORT": str(defaults.room_port),
        "YUGIAI_TURN_TIME_BUDGET_SECONDS": str(defaults.turn_time_budget_seconds),
        "YUGIAI_SOCKET_TIMEOUT_SECONDS": str(defaults.socket_timeout_seconds),
        "YUGIAI_LOG_LEVEL": defaults.log_level,
        **os.environ,
    }
    return AppConfig.from_env(environment)


def run(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    namespace = parser.parse_args(list(argv) if argv is not None else None)
    values = _parse_launch_arguments(parser, namespace.launch_arguments)
    config = _load_config()
    logger = configure_logging(config.log_level)

    if values.get("Host", "").strip().casefold() == "self":
        host_config = _build_self_host_config(parser, values)
        connection_info = _build_self_host_connection_info(parser, values)
        try:
            outcome = host_launcher.launch_host_and_connect(
                host_config,
                connection_info,
                timeout_seconds=config.socket_timeout_seconds,
                client_factory=ProtocolClient,
                engine_factory=EngineBinding,
                session_factory=ProtocolSession,
            )
        except host_launcher.HostLaunchError as error:
            error_message = f"connection aborted: {error}"
            print(error_message, file=sys.stderr)
            logger.error(error_message)
            return 1

        logger.info("connected to self-hosted duel room")
        exit_code = 0
        try:
            reason = host_launcher.wait_for_self_host_termination(outcome.session)
            logger.info("self-host mode exiting: %s", reason)
        except host_launcher.HostLaunchError as error:
            error_message = f"connection aborted: {error}"
            print(error_message, file=sys.stderr)
            logger.error(error_message)
            exit_code = 1
        finally:
            outcome.session.disconnect()
            host_launcher.shutdown_self_host_runtime(outcome.session)
        return exit_code

    connection_info = parse_connection_info(argv)

    logger.info(
        "connecting to duel room host=%s port=%s",
        connection_info.host,
        connection_info.port,
    )
    outcome = initiate_lobby_handshake(
        connection_info,
        timeout_seconds=config.socket_timeout_seconds,
        client_factory=ProtocolClient,
        engine_factory=EngineBinding,
        session_factory=ProtocolSession,
    )
    if not outcome.succeeded:
        error_message = f"connection aborted: {outcome.failure_reason}"
        print(error_message, file=sys.stderr)
        logger.error(error_message)
        return 1
    logger.info("connected to duel room")

    try:
        signal.pause()
    finally:
        outcome.session.disconnect()

    return 0


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return run(argv)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
