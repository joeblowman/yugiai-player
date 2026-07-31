from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum


def utc_now() -> datetime:
    return datetime.now(UTC)


class Seat(StrEnum):
    PLAYER_1 = "PLAYER_1"
    PLAYER_2 = "PLAYER_2"


class DuelPhase(StrEnum):
    DRAW = "DRAW"
    STANDBY = "STANDBY"
    MAIN1 = "MAIN1"
    BATTLE = "BATTLE"
    MAIN2 = "MAIN2"
    END = "END"


class TurnOwner(StrEnum):
    SELF = "SELF"
    OPPONENT = "OPPONENT"


class DuelStatus(StrEnum):
    CONNECTING = "CONNECTING"
    ACTIVE = "ACTIVE"
    ENDED_WIN = "ENDED_WIN"
    ENDED_LOSS = "ENDED_LOSS"
    ENDED_DRAW = "ENDED_DRAW"
    ABORTED = "ABORTED"


class ActionType(StrEnum):
    SUMMON = "SUMMON"
    SET = "SET"
    ACTIVATE = "ACTIVATE"
    ATTACK = "ATTACK"
    CHAIN_RESPOND = "CHAIN_RESPOND"
    PASS = "PASS"
    SELECT_TARGET = "SELECT_TARGET"
    YES_NO = "YES_NO"
    OPTION_SELECT = "OPTION_SELECT"
    REVEAL = "REVEAL"
    SELECT_CARD = "SELECT_CARD"
    SELECT_POSITION = "SELECT_POSITION"


class DecisionKind(StrEnum):
    MAIN_PHASE_ACTION = "MAIN_PHASE_ACTION"
    ATTACK_DECLARATION = "ATTACK_DECLARATION"
    CHAIN_RESPONSE = "CHAIN_RESPONSE"
    TARGET_SELECTION = "TARGET_SELECTION"
    YES_NO = "YES_NO"
    OPTION_SELECT = "OPTION_SELECT"


@dataclass(slots=True)
class RoomInfo:
    host: str
    port: int
    room_name: str | None = None
    password: str | None = None


@dataclass(slots=True)
class CardRef:
    card_id: int
    controller: Seat | None = None
    location: str | None = None
    sequence: int | None = None
    face_down: bool = False
    name: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "card_id": self.card_id,
            "controller": self.controller.value if self.controller else None,
            "location": self.location,
            "sequence": self.sequence,
            "face_down": self.face_down,
            "name": self.name,
        }


@dataclass(slots=True)
class FieldState:
    monster_zones: tuple[CardRef, ...] = ()
    spell_trap_zones: tuple[CardRef, ...] = ()
    graveyard: tuple[CardRef, ...] = ()
    banished: tuple[CardRef, ...] = ()
    hand: tuple[CardRef, ...] = ()
    hand_count: int = 0
    extra_deck_count: int = 0
    face_down_count: int = 0

    def __post_init__(self) -> None:
        if self.hand_count == 0 and self.hand:
            self.hand_count = len(self.hand)

    def for_opponent_view(self) -> FieldState:
        return replace(
            self,
            hand=(),
            hand_count=self.hand_count or len(self.hand),
        )


@dataclass(slots=True)
class ChainLink:
    source_card: CardRef | None = None
    effect_description: str | None = None
    controller: Seat | None = None
    chain_index: int | None = None


@dataclass(slots=True)
class LifeTotals:
    self_points: int
    opponent_points: int

