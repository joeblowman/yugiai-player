from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from models.candidate_action import CandidateAction
from models.game_context import GameContext
from planning.plan import Plan

TransitionFn = Callable[[GameContext, CandidateAction], GameContext]
EvaluateFn = Callable[[GameContext], float]
CandidateProviderFn = Callable[[GameContext], Sequence[GameContext]]


SearchPlan = Plan


@dataclass(slots=True)
class _SearchConfig:
    max_depth: int
    branching_factor: int | None
    score_prune_margin: float | None
    stop_after_score: float | None


def generate_plan(
    initial_context: GameContext,
    transition_fn: TransitionFn,
    evaluate_fn: EvaluateFn,
    *,
    max_depth: int,
    time_budget_ms: int | None = None,
    determinized_candidates: Sequence[GameContext] | None = None,
    candidate_provider: CandidateProviderFn | None = None,
    branching_factor: int | None = None,
    score_prune_margin: float | None = None,
    stop_after_score: float | None = None,
) -> Plan:
    """Compute a bounded-depth action sequence using iterative deepening.

    The search only consumes the information-set contexts passed in by the caller
    (`determinized_candidates` / `candidate_provider`) and never attempts to infer
    hidden state directly.
    """
    context_version = getattr(initial_context, "version", None)
    if max_depth <= 0:
        return Plan.from_search_output(
            steps=(),
            projected_score=float(evaluate_fn(initial_context)),
            context=initial_context,
            depth_reached=0,
            context_version=context_version,
        )

    contexts = _resolve_information_set(
        initial_context,
        determinized_candidates=determinized_candidates,
        candidate_provider=candidate_provider,
    )
    if not contexts:
        contexts = (initial_context,)

    deadline = None
    if time_budget_ms is not None and time_budget_ms > 0:
        deadline = time.monotonic() + (time_budget_ms / 1000.0)

    config = _SearchConfig(
        max_depth=max_depth,
        branching_factor=branching_factor,
        score_prune_margin=score_prune_margin,
        stop_after_score=stop_after_score,
    )

    best_plan = Plan.from_search_output(
        steps=(),
        projected_score=float("-inf"),
        context=initial_context,
        depth_reached=0,
        context_version=context_version,
    )
    for depth in range(1, max_depth + 1):
        if _time_exceeded(deadline):
            break

        depth_plan = _search_depth(
            contexts=contexts,
            transition_fn=transition_fn,
            evaluate_fn=evaluate_fn,
            depth=depth,
            deadline=deadline,
            config=config,
            initial_context=initial_context,
            context_version=context_version,
        )

        if depth_plan is not None and depth_plan.projected_score > best_plan.projected_score:
            best_plan = depth_plan

        if best_plan.projected_score != float("-inf") and _meets_stop_condition(best_plan, config):
            break

    if best_plan.projected_score == float("-inf"):
        return Plan.from_search_output(
            steps=(),
            projected_score=float(evaluate_fn(initial_context)),
            context=initial_context,
            depth_reached=0,
            context_version=context_version,
        )
    return best_plan


def _resolve_information_set(
    initial_context: GameContext,
    *,
    determinized_candidates: Sequence[GameContext] | None,
    candidate_provider: CandidateProviderFn | None,
) -> tuple[GameContext, ...]:
    if determinized_candidates is not None:
        return tuple(determinized_candidates)
    if candidate_provider is not None:
        return tuple(candidate_provider(initial_context))
    return (initial_context,)


def _search_depth(
    *,
    contexts: tuple[GameContext, ...],
    transition_fn: TransitionFn,
    evaluate_fn: EvaluateFn,
    depth: int,
    deadline: float | None,
    config: _SearchConfig,
    initial_context: GameContext,
    context_version: int | None,
) -> Plan | None:
    aggregate_scores: dict[str, list[float]] = {}
    aggregate_steps: dict[str, tuple[CandidateAction, ...]] = {}
    aggregate_best_values: dict[str, float] = {}
    aggregate_best_action_ids: dict[str, str] = {}

    for context in contexts:
        if _time_exceeded(deadline):
            break

        value, steps = _max_search(
            context=context,
            transition_fn=transition_fn,
            evaluate_fn=evaluate_fn,
            depth=depth,
            alpha=float("-inf"),
            beta=float("inf"),
            deadline=deadline,
            config=config,
        )
        if value is None:
            continue

        first_action_id = steps[0].action_id if steps else ""
        aggregate_scores.setdefault(first_action_id, []).append(float(value))
        existing_best_value = aggregate_best_values.get(first_action_id)
        if existing_best_value is None or float(value) > existing_best_value:
            aggregate_best_values[first_action_id] = float(value)
            aggregate_steps[first_action_id] = steps
            aggregate_best_action_ids[first_action_id] = first_action_id

    if not aggregate_scores:
        return None

    sampled = len(contexts)
    best_action_id = min(
        aggregate_scores,
        key=lambda action_id: (-max(aggregate_scores[action_id]) / sampled, action_id),
    )
    projected_score = max(aggregate_scores[best_action_id])
    return Plan.from_search_output(
        steps=aggregate_steps[best_action_id],
        projected_score=projected_score,
        context=initial_context,
        depth_reached=depth,
        context_version=context_version,
    )


def _max_search(
    *,
    context: GameContext,
    transition_fn: TransitionFn,
    evaluate_fn: EvaluateFn,
    depth: int,
    alpha: float,
    beta: float,
    deadline: float | None,
    config: _SearchConfig,
) -> tuple[float | None, tuple[CandidateAction, ...]]:
    if _time_exceeded(deadline):
        return None, ()

    legal_actions = context.legal_actions
    if depth == 0 or not legal_actions:
        return float(evaluate_fn(context)), ()

    actions = _ordered_actions(legal_actions, branching_factor=config.branching_factor)
    best_value = float("-inf")
    best_steps: tuple[CandidateAction, ...] = ()

    for action in actions:
        if _time_exceeded(deadline):
            break

        next_context = transition_fn(context, action)
        child_value, child_steps = _max_search(
            context=next_context,
            transition_fn=transition_fn,
            evaluate_fn=evaluate_fn,
            depth=depth - 1,
            alpha=alpha,
            beta=beta,
            deadline=deadline,
            config=config,
        )
        if child_value is None:
            continue

        score = child_value
        if score > best_value:
            best_value = score
            best_steps = (action, *child_steps)

        alpha = max(alpha, score)
        if beta <= alpha:
            break

        if (
            config.score_prune_margin is not None
            and best_value != float("-inf")
            and score + config.score_prune_margin < best_value
        ):
            continue

    if best_value == float("-inf"):
        return float(evaluate_fn(context)), ()
    return best_value, best_steps


def _ordered_actions(
    legal_actions: Iterable[CandidateAction],
    *,
    branching_factor: int | None,
) -> tuple[CandidateAction, ...]:
    ordered = tuple(sorted(legal_actions, key=lambda action: action.score, reverse=True))
    if branching_factor is None or branching_factor <= 0:
        return ordered
    return ordered[:branching_factor]


def _time_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def _meets_stop_condition(plan: Plan, config: _SearchConfig) -> bool:
    if config.stop_after_score is not None and plan.projected_score >= config.stop_after_score:
        return True
    return False