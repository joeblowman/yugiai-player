from __future__ import annotations

import pytest

from models.room_host_config import RoomHostConfig


def _host_config(**overrides: object) -> RoomHostConfig:
    values = {
        "host": "127.0.0.1",
        "port": 7911,
        "room_name": "YugiAI Test Room",
        "room_password": "",
        "protocol_version": 0x1361,
        "mode": "single",
        "best_of": 1,
        "config_file": None,
    }
    values.update(overrides)
    return RoomHostConfig(**values)  # type: ignore[arg-type]


def test_room_host_config_accepts_valid_values() -> None:
    config = _host_config()

    assert config.host == "127.0.0.1"
    assert config.port == 7911
    assert config.room_name == "YugiAI Test Room"


def test_room_host_config_rejects_unsupported_mode() -> None:
    with pytest.raises(ValueError, match="mode must be one of single, match, tag, or rush"):
        _host_config(mode="invalid")


def test_room_host_config_rejects_empty_config_file_when_provided() -> None:
    with pytest.raises(ValueError, match="config_file must be a non-empty string when provided"):
        _host_config(config_file="   ")