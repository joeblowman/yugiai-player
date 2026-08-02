from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping


_SUPPORTED_MODES = {"single", "match", "tag", "rush"}


def _coerce_integer(value: object, *, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer")
    return value


def _coerce_text(value: object, *, field_name: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    text = value.strip()
    if not allow_empty and not text:
        raise ValueError(f"{field_name} is required")
    return text


def _lookup_value(values: Mapping[str, object], *names: str) -> object | None:
    for name in names:
        if name in values:
            return values[name]
    return None


@dataclass(slots=True)
class RoomHostConfig:
    host: str
    port: int
    room_name: str
    room_password: str
    protocol_version: int
    mode: str = "single"
    best_of: int = 1
    config_file: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.host, str) or not self.host.strip():
            raise ValueError("host is required")
        if isinstance(self.port, bool) or not isinstance(self.port, int):
            raise ValueError("port must be an integer")
        if not 1 <= self.port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        if not isinstance(self.room_name, str) or not self.room_name.strip():
            raise ValueError("room_name is required")
        if not isinstance(self.room_password, str):
            raise ValueError("room_password must be a string")
        if isinstance(self.protocol_version, bool) or not isinstance(
            self.protocol_version, int
        ):
            raise ValueError("protocol_version must be an integer")
        if self.protocol_version < 0:
            raise ValueError("protocol_version must be non-negative")
        if not isinstance(self.mode, str) or not self.mode.strip():
            raise ValueError("mode is required")
        if self.mode.casefold() not in _SUPPORTED_MODES:
            raise ValueError("mode must be one of single, match, tag, or rush")
        if isinstance(self.best_of, bool) or not isinstance(self.best_of, int):
            raise ValueError("best_of must be an integer")
        if self.best_of < 1:
            raise ValueError("best_of must be at least 1")
        if self.config_file is not None and not isinstance(self.config_file, str):
            raise ValueError("config_file must be a string when provided")
        if isinstance(self.config_file, str) and not self.config_file.strip():
            raise ValueError("config_file must be a non-empty string when provided")

    @classmethod
    def from_mapping(cls, values: Mapping[str, object]) -> RoomHostConfig:
        host = _coerce_text(
            _lookup_value(values, "host", "Host"), field_name="host"
        )
        port = _coerce_integer(_lookup_value(values, "port", "Port"), field_name="port")
        room_name = _coerce_text(
            _lookup_value(values, "room_name", "Name"), field_name="room_name"
        )
        room_password_value = _lookup_value(values, "room_password", "Password")
        room_password = "" if room_password_value is None else _coerce_text(
            room_password_value, field_name="room_password", allow_empty=True
        )
        protocol_version = _coerce_integer(
            _lookup_value(values, "protocol_version", "Version"),
            field_name="protocol_version",
        )
        mode_value = _lookup_value(values, "mode", "Mode")
        mode = "single" if mode_value is None else _coerce_text(
            mode_value, field_name="mode"
        ).casefold()
        best_of_value = _lookup_value(values, "best_of", "BestOf")
        best_of = 1 if best_of_value is None else _coerce_integer(
            best_of_value, field_name="best_of"
        )
        config_file_value = _lookup_value(values, "config_file", "ConfigFile")
        config_file = None
        if config_file_value is not None:
            config_file = _coerce_text(
                config_file_value, field_name="config_file"
            )

        return cls(
            host=host,
            port=port,
            room_name=room_name,
            room_password=room_password,
            protocol_version=protocol_version,
            mode=mode,
            best_of=best_of,
            config_file=config_file,
        )