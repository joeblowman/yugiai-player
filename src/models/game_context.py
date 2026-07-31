from __future__ import annotations

from dataclasses import dataclass, field, replace

from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.types import ChainLink, FieldState


@dataclass(slots=True)
class GameContext:
    self_field: FieldState
    opponent_field: FieldState
    chain_stack: tuple[ChainLink, ...] = field(default_factory=tuple)
    legal_actions: tuple[CandidateAction, ...] = field(default_factory=tuple)
    decision_point: DecisionPoint | None = None

    @classmethod
    def from_visible_state(
        cls,
        self_field: FieldState,
        opponent_field: FieldState,
        chain_stack: tuple[ChainLink, ...] = (),
        legal_actions: tuple[CandidateAction, ...] = (),
        decision_point: DecisionPoint | None = None,
    ) -> GameContext:
        context = cls(
            self_field=self_field,
            opponent_field=opponent_field.for_opponent_view(),
            chain_stack=chain_stack,
            legal_actions=legal_actions,
            decision_point=decision_point,
        )
        if context.decision_point is not None:
            context.decision_point.bind_context(context)
        return context

    def bind_decision_point(self, decision_point: DecisionPoint) -> None:
        self.decision_point = decision_point
        self.decision_point.bind_context(self)

    def with_legal_actions(self, legal_actions: tuple[CandidateAction, ...]) -> GameContext:
        return replace(self, legal_actions=legal_actions)

