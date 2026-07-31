from __future__ import annotations

from dataclasses import dataclass

from models.types import ActionType, CardRef


@dataclass(slots=True)
class CandidateAction:
    action_id: str
    action_type: ActionType
    source_card: CardRef | None = None
    score: float = 0.0
    rank: int = 0

