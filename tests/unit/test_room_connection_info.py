from __future__ import annotations

import pytest

from models.room_connection_info import RoomConnectionInfo


def _connection_info(**overrides: object) -> RoomConnectionInfo:
    values = {
        "host": "127.0.0.1",
        "port": 7911,
        "room_password": "",
        "protocol_version": 0x1361,
        "display_name": "YugiAI",
        "deck_selection": "decks/test.ydk",
    }
    values.update(overrides)
    return RoomConnectionInfo(**values)  # type: ignore[arg-type]


def test_room_connection_info_accepts_valid_tcp_connection_details() -> None:
    connection_info = _connection_info()

    assert connection_info.host == "127.0.0.1"
    assert connection_info.port == 7911


@pytest.mark.parametrize("host", ["", "   ", None])
def test_room_connection_info_requires_host(host: object) -> None:
    with pytest.raises(ValueError, match="host is required"):
        _connection_info(host=host)


@pytest.mark.parametrize("port", [None, True, "7911"])
def test_room_connection_info_requires_integer_port(port: object) -> None:
    with pytest.raises(ValueError, match="port must be an integer"):
        _connection_info(port=port)


@pytest.mark.parametrize("port", [0, 65536])
def test_room_connection_info_requires_tcp_port_range(port: int) -> None:
    with pytest.raises(ValueError, match="port must be between 1 and 65535"):
        _connection_info(port=port)


def test_empty_room_password_is_allowed_when_room_has_no_join_condition() -> None:
    connection_info = _connection_info(room_password="")

    connection_info.validate_room_password(room_requires_password=False)


def test_empty_room_password_is_rejected_when_room_requires_one() -> None:
    connection_info = _connection_info(room_password="")

    with pytest.raises(ValueError, match="room password is required"):
        connection_info.validate_room_password(room_requires_password=True)
