from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from models.types import DecisionKind

if TYPE_CHECKING:
    from models.game_context import GameContext


@dataclass(slots=True)
class DecisionPoint:
    kind: DecisionKind
    deadline: datetime | None = None
    context_ref: GameContext | None = field(default=None, repr=False, compare=False)

    def bind_context(self, context: GameContext) -> None:
        self.context_ref = context

