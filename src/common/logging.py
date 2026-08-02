from __future__ import annotations

import logging
import sys
from logging import Logger

from models.candidate_action import CandidateAction
from models.decision_trace import DecisionTrace, DecisionTraceStep


def configure_logging(level: int | str = logging.INFO) -> Logger:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    return logging.getLogger("yugiai-player")


def format_action_label(action: CandidateAction | None) -> str:
    if action is None:
        return "<none>"

    source_card = getattr(action, "source_card", None)
    if source_card is not None:
        name = getattr(source_card, "name", None)
        if name:
            return str(name)
        card_id = getattr(source_card, "card_id", None)
        if card_id is not None:
            return f"card#{card_id}"

    action_id = getattr(action, "action_id", None)
    if action_id:
        return str(action_id)
    return str(action)


def format_decision_trace(trace: DecisionTrace | None) -> str:
    if trace is None:
        return ""
    return trace.to_text()


def build_decision_trace(action: CandidateAction | None, *, detail: str | None = None) -> DecisionTrace:
    action_label = format_action_label(action)
    summary = detail or f"selected {action_label}"
    return DecisionTrace(steps=(DecisionTraceStep("select", summary),))


def report_bootstrap_failure(
    message: str,
    *,
    error: BaseException | None = None,
    logger: Logger | None = None,
) -> None:
    """Emit startup failures to stderr and logging with consistent formatting."""
    bootstrap_logger = logger or logging.getLogger("yugiai-player.bootstrap")
    rendered = f"bootstrap failure: {message}"
    stream = getattr(sys, "__stderr__", sys.stderr)
    print(rendered, file=stream, flush=True)

    if error is None:
        bootstrap_logger.error(rendered)
        return

    print(f"{type(error).__name__}: {error}", file=stream, flush=True)
    bootstrap_logger.error(rendered, exc_info=error)

