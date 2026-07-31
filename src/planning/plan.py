from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from uuid import uuid4

from models.candidate_action import CandidateAction
from models.game_context import GameContext

TransitionFn = Callable[[GameContext, CandidateAction], GameContext]
EvaluateFn = Callable[[GameContext], float]


def _card_key(card: object | None) -> tuple[object, ...]:
    if card is None:
        return ()

    return (
        getattr(card, "card_id", None),
        getattr(getattr(card, "controller", None), "value", None),
        getattr(card, "location", None),
        getattr(card, "sequence", None),
        getattr(card, "face_down", None),
        getattr(card, "name", None),
    )


def _field_key(field_state: object) -> tuple[object, ...]:
    return (
        tuple(_card_key(card) for card in getattr(field_state, "monster_zones", ())),
        tuple(_card_key(card) for card in getattr(field_state, "spell_trap_zones", ())),
        tuple(_card_key(card) for card in getattr(field_state, "graveyard", ())),
        tuple(_card_key(card) for card in getattr(field_state, "banished", ())),
        tuple(_card_key(card) for card in getattr(field_state, "hand", ())),
        getattr(field_state, "hand_count", 0),
        getattr(field_state, "extra_deck_count", 0),
        getattr(field_state, "face_down_count", 0),
    )


def context_fingerprint(context: GameContext) -> str:
    key = (
        _field_key(context.self_field),
        _field_key(context.opponent_field),
        tuple(
            (
                _card_key(link.source_card),
                link.effect_description,
                getattr(link.controller, "value", None),
                link.chain_index,
            )
            for link in context.chain_stack
        ),
        tuple(
            (
                action.action_id,
                action.action_type.value,
                _card_key(action.source_card),
            )
            for action in context.legal_actions
        ),
        getattr(getattr(context.decision_point, "kind", None), "value", None),
    )
    return hashlib.sha256(repr(key).encode("utf-8")).hexdigest()


@dataclass(slots=True)
class Plan:
    plan_id: str
    steps: tuple[CandidateAction, ...]
    projected_score: float
    horizon: int
    depth_reached: int = 0
    context_version: int | None = None
    context_signature: str = ""
    invalidated: bool = False
    invalidation_reason: str | None = None

    @classmethod
    def from_search_output(
        cls,
        *,
        steps: tuple[CandidateAction, ...],
        projected_score: float,
        context: GameContext,
        depth_reached: int,
        context_version: int | None = None,
        plan_id: str | None = None,
    ) -> Plan:
        return cls(
            plan_id=plan_id or uuid4().hex,
            steps=steps,
            projected_score=float(projected_score),
            horizon=len(steps),
            depth_reached=depth_reached,
            context_version=context_version,
            context_signature=context_fingerprint(context),
        )

    def mark_invalid(self, reason: str) -> None:
        self.invalidated = True
        self.invalidation_reason = reason

    def _mark_valid(self) -> None:
        self.invalidated = False
        self.invalidation_reason = None

    def needs_reevaluation(
        self, context: GameContext, *, context_version: int | None = None
    ) -> bool:
        if self.invalidated:
            return True
        if (
            context_version is not None
            and self.context_version is not None
            and context_version != self.context_version
        ):
            return True
        return context_fingerprint(context) != self.context_signature

    def reevaluate(
        self,
        *,
        context: GameContext,
        transition_fn: TransitionFn,
        evaluate_fn: EvaluateFn,
        context_version: int | None = None,
    ) -> Plan:
        if not self.needs_reevaluation(context, context_version=context_version):
            return self

        cursor = context
        for step in self.steps:
            legal_action_ids = {action.action_id for action in cursor.legal_actions}
            if step.action_id not in legal_action_ids:
                self.mark_invalid(
                    f"step '{step.action_id}' is no longer legal after intervening state changes"
                )
                return self
            cursor = transition_fn(cursor, step)

        self.projected_score = float(evaluate_fn(cursor))
        self.horizon = len(self.steps)
        self.context_signature = context_fingerprint(context)
        self.context_version = context_version
        self._mark_valid()
        return self


def revalidate_or_invalidate_plan(
    plan: Plan,
    *,
    context: GameContext,
    transition_fn: TransitionFn,
    evaluate_fn: EvaluateFn,
    context_version: int | None = None,
) -> Plan:
    return plan.reevaluate(
        context=context,
        transition_fn=transition_fn,
        evaluate_fn=evaluate_fn,
        context_version=context_version,
    )