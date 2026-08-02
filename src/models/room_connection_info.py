from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class RoomConnectionInfo:
    host: str
    port: int
    room_password: str
    protocol_version: int
    display_name: str
    deck_selection: str

    def __post_init__(self) -> None:
        if not isinstance(self.host, str) or not self.host.strip():
            raise ValueError("host is required")
        if isinstance(self.port, bool) or not isinstance(self.port, int):
            raise ValueError("port must be an integer")
        if not 1 <= self.port <= 65535:
            raise ValueError("port must be between 1 and 65535")

    def validate_room_password(self, *, room_requires_password: bool) -> None:
        if room_requires_password and not self.room_password:
            raise ValueError("room password is required for a password-protected room")
