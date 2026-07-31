from __future__ import annotations

import argparse
import signal
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from common.logging import configure_logging
from config import AppConfig
from engine.binding import EngineBinding
from models.duel_session import DuelSession
from models.types import RoomInfo, Seat
from protocol.client import ProtocolClient
from protocol.session import ProtocolSession


@dataclass(slots=True)
class ParsedArgs:
    host: str
    port: int


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yugiai-player",
        description="Connect the yugiai-player bot to an EDOPro duel room.",
    )
    parser.add_argument("host", nargs="?", help="duel room host")
    parser.add_argument("port", nargs="?", type=int, help="duel room port")
    return parser


def parse_args(argv: Sequence[str] | None = None) -> ParsedArgs:
    parser = build_parser()
    parsed = parser.parse_args(list(argv) if argv is not None else None)
    config = AppConfig.from_env()

    host = parsed.host or config.room_host
    port = parsed.port or config.room_port
    return ParsedArgs(host=host, port=port)


def run(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    config = AppConfig.from_env()
    logger = configure_logging(config.log_level)

    room_info = RoomInfo(host=args.host, port=args.port)
    duel_session = DuelSession(session_id="cli-session", room_info=room_info, seat=Seat.PLAYER_1)
    client = ProtocolClient(room_info=room_info, timeout_seconds=config.socket_timeout_seconds)
    session = ProtocolSession(client=client, engine=EngineBinding(), duel_session=duel_session)

    logger.info("connecting to duel room host=%s port=%s", args.host, args.port)
    session.connect(room_info)
    logger.info("connected to duel room")

    try:
        signal.pause()
    finally:
        session.disconnect()

    return 0


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return run(argv)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))