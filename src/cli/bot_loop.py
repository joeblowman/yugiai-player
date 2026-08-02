from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from engine.binding import EngineBinding
from evaluation.default_policy import select_default_action
from evaluation.ranker import select_best_action
from common.logging import build_decision_trace, format_action_label, format_decision_trace
from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.room_connection_info import RoomConnectionInfo
from models.scoring_profile import ScoringProfile
from models.types import DecisionKind, DuelPhase, DuelStatus, RoomInfo, Seat
from planning.search import generate_plan
from protocol.client import ProtocolClient
from protocol.session import ProtocolSession

logger = logging.getLogger(__name__)

_DEFAULT_PLANNING_MAX_DEPTH = 2
_DEFAULT_PLANNING_BUFFER_MS = 50
_PLANNING_ELIGIBLE_DECISION_KINDS = frozenset(
    {
        DecisionKind.MAIN_PHASE_ACTION,
        DecisionKind.ATTACK_DECLARATION,
    }
)


class ContextProvider(Protocol):
    def __call__(self, decision_point: DecisionPoint) -> GameContext:
        ...


class ClientFactory(Protocol):
    def __call__(
        self,
        *,
        room_info: RoomConnectionInfo,
        timeout_seconds: float,
    ) -> ProtocolClient:
        ...


class SessionFactory(Protocol):
    def __call__(
        self,
        *,
        client: ProtocolClient,
        engine: EngineBinding,
        duel_session: DuelSession,
    ) -> ProtocolSession:
        ...


@dataclass(frozen=True, slots=True)
class LobbyHandshakeOutcome:
    """Caller-visible result of one independently constructed lobby connection."""

    session: ProtocolSession
    failure_reason: str | None

    @property
    def succeeded(self) -> bool:
        return self.failure_reason is None


def _new_cli_session_id() -> str:
    return f"cli-{uuid4()}"


def initiate_lobby_handshake(
    connection_info: RoomConnectionInfo,
    *,
    timeout_seconds: float,
    client_factory: ClientFactory = ProtocolClient,
    engine_factory: Callable[[], EngineBinding] = EngineBinding,
    session_factory: SessionFactory = ProtocolSession,
    session_id_factory: Callable[[], str] = _new_cli_session_id,
) -> LobbyHandshakeOutcome:
    """Construct an isolated runtime and immediately perform its lobby handshake."""
    duel_session = DuelSession(
        session_id=session_id_factory(),
        room_info=RoomInfo(host=connection_info.host, port=connection_info.port),
        seat=Seat.PLAYER_1,
    )
    client = client_factory(room_info=connection_info, timeout_seconds=timeout_seconds)
    session = session_factory(
        client=client,
        engine=engine_factory(),
        duel_session=duel_session,
    )

    session.connect(connection_info)

    return LobbyHandshakeOutcome(
        session=session,
        failure_reason=duel_session.lobby_session.failure_reason,
    )


@dataclass(slots=True)
class BotDecisionLoop:
    session: ProtocolSession
    planning_max_depth: int = _DEFAULT_PLANNING_MAX_DEPTH
    planning_buffer_ms: int = _DEFAULT_PLANNING_BUFFER_MS
    scoring_profile: ScoringProfile | None = None
    model_score_fn: Callable[[GameContext, CandidateAction], float | None] | None = None

    def run(
        self,
        decision_points: Iterable[DecisionPoint],
        context_provider: ContextProvider,
    ) -> list[CandidateAction]:
        submitted_actions: list[CandidateAction] = []
        duel_session = self.session.duel_session
        previous_phase = duel_session.phase
        joined_logged = False

        def log_join() -> None:
            logger.info(
                "joined duel session %s as %s at phase %s",
                duel_session.session_id,
                duel_session.seat.value,
                duel_session.phase.value,
            )

        def log_phase_change(current_phase: DuelPhase) -> None:
            logger.info("duel phase changed: %s -> %s", previous_phase.value, current_phase.value)

        def log_terminal_result() -> None:
            if duel_session.status in {
                DuelStatus.ENDED_WIN,
                DuelStatus.ENDED_LOSS,
                DuelStatus.ENDED_DRAW,
                DuelStatus.ABORTED,
            }:
                logger.info("duel ended with status %s", duel_session.status.value)

        for decision_point in decision_points:
            if not joined_logged:
                log_join()
                joined_logged = True

            context = context_provider(decision_point)
            if context.decision_point is None:
                context.bind_decision_point(decision_point)
            elif context.decision_point is not decision_point:
                context.decision_point = decision_point
                decision_point.bind_context(context)

            current_phase = duel_session.phase
            if current_phase != previous_phase:
                log_phase_change(current_phase)
                previous_phase = current_phase

            action = self._choose_action(context, decision_point.deadline)
            self.session.submit_candidate_action(action)
            submitted_actions.append(action)

        log_terminal_result()

        return submitted_actions

    def _choose_action(
        self,
        context: GameContext,
        deadline: datetime | None = None,
    ) -> CandidateAction:
        planning_time_budget_ms = self._remaining_budget_ms(deadline)
        legal_actions = self.session.engine.query_legal_actions(context)
        if not legal_actions:
            return select_default_action(context)

        evaluated_context = context.with_legal_actions(tuple(legal_actions))

        planned_action = self._select_planned_action(
            evaluated_context,
            planning_time_budget_ms=planning_time_budget_ms,
        )
        if planned_action is not None:
            self._log_decision_choice(evaluated_context, planned_action, reason="planned")
            return planned_action

        best_action = select_best_action(
            evaluated_context,
            profile=self._resolve_profile(evaluated_context),
            model_score_fn=self.model_score_fn,
        )
        profile = self._resolve_profile(evaluated_context)
        if best_action is not None and float(best_action.score) > float(profile.pass_score):
            self._log_decision_choice(evaluated_context, best_action, reason="scored")
            return best_action

        fallback_action = select_default_action(evaluated_context)
        self._log_decision_choice(evaluated_context, fallback_action, reason="fallback")
        return fallback_action

    def _select_planned_action(
        self,
        context: GameContext,
        *,
        planning_time_budget_ms: int,
    ) -> CandidateAction | None:
        decision_point = context.decision_point
        if decision_point is None or decision_point.kind not in _PLANNING_ELIGIBLE_DECISION_KINDS:
            return None

        if planning_time_budget_ms <= 0:
            return None

        try:
            plan = generate_plan(
                initial_context=context,
                transition_fn=self._simulate_transition,
                evaluate_fn=self._evaluate_context,
                max_depth=self.planning_max_depth,
                time_budget_ms=planning_time_budget_ms,
            )
        except Exception:
            logger.exception("planner failed; falling back to single-step evaluation")
            return None

        if not plan.steps:
            return None

        best_single_step = select_best_action(
            context,
            profile=self._resolve_profile(context),
            model_score_fn=self.model_score_fn,
        )
        best_single_step_score = None
        if best_single_step is not None:
            best_single_step_score = float(best_single_step.score)
        if best_single_step_score is None:
            return None

        first_step = plan.steps[0]
        legal_actions = {action.action_id: action for action in context.legal_actions}
        planned_action = legal_actions.get(first_step.action_id)
        if planned_action is None:
            return None

        plan_score = getattr(plan, "projected_score", None)
        if plan_score is None:
            return planned_action
        if float(plan_score) <= best_single_step_score:
            return None
        return planned_action

    def _resolve_profile(self, context: GameContext) -> ScoringProfile:
        decision_point = context.decision_point
        if decision_point is not None and decision_point.scoring_profile is not None:
            return decision_point.scoring_profile
        if self.scoring_profile is not None:
            return self.scoring_profile
        return ScoringProfile()

    def _remaining_budget_ms(self, deadline: datetime | None) -> int:
        if deadline is None:
            return 0

        now = datetime.now(UTC)
        effective_deadline = (
            deadline if deadline.tzinfo is not None else deadline.replace(tzinfo=UTC)
        )
        remaining_ms = int((effective_deadline - now).total_seconds() * 1000)
        return max(0, remaining_ms - self.planning_buffer_ms)

    def _log_decision_choice(
        self,
        context: GameContext,
        action: CandidateAction,
        *,
        reason: str,
    ) -> None:
        trace = context.decision_point.trace if context.decision_point is not None else None
        if trace is None:
            trace = build_decision_trace(
                action,
                detail=f"{reason}: {format_action_label(action)}",
            )
        else:
            trace = trace

        logger.info(
            "decision %s: %s (score=%.2f)",
            reason,
            format_action_label(action),
            float(action.score),
        )
        if format_decision_trace(trace):
            logger.debug("decision trace: %s", format_decision_trace(trace))

    def _simulate_transition(self, context: GameContext, action: CandidateAction) -> GameContext:
        simulated_context = self.session.engine.fork_context(context)
        try:
            simulated_context = self.session.engine.submit_action(action, simulated_context)
        except Exception:
            legal_actions = self.session.engine.query_legal_actions(simulated_context)
            return simulated_context.with_legal_actions(tuple(legal_actions))
        legal_actions = self.session.engine.query_legal_actions(simulated_context)
        return simulated_context.with_legal_actions(tuple(legal_actions))

    def _evaluate_context(self, context: GameContext) -> float:
        best_action = select_best_action(
            context,
            profile=self._resolve_profile(context),
            model_score_fn=self.model_score_fn,
        )
        if best_action is None:
            return 0.0
        return float(best_action.score)


def run_bot_decision_loop(
    session: ProtocolSession,
    decision_points: Iterable[DecisionPoint],
    context_provider: ContextProvider,
) -> list[CandidateAction]:
    return BotDecisionLoop(session=session).run(decision_points, context_provider)