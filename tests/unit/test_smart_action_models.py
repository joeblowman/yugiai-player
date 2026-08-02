import pytest

from config import AppConfig
from models import DecisionTrace, DecisionTraceStep, DecisionPoint, ScoringProfile
from models.types import DecisionKind


def test_scoring_profile_defaults_and_validation() -> None:
    profile = ScoringProfile()

    assert profile.pass_score == 0.0
    assert profile.base_action_penalty == -0.05
    assert profile.activation_score == -0.1
    assert profile.visible_threat_removal_bonus == 2.0
    assert profile.visible_monster_bonus == 0.25

    with pytest.raises(ValueError):
        ScoringProfile(visible_monster_bonus=-0.1)

    with pytest.raises(ValueError):
        ScoringProfile(visible_threat_removal_bonus=float("nan"))


def test_decision_trace_formatting_helpers() -> None:
    step = DecisionTraceStep("select", "Best immediate action", score=0.75)
    trace = DecisionTrace(steps=(step, DecisionTraceStep("explain", "Visible threat removed")))

    assert step.to_text() == "select: Best immediate action [score=0.75]"
    assert trace.to_text() == (
        "select: Best immediate action [score=0.75]\n"
        "explain: Visible threat removed"
    )


def test_app_config_loads_scoring_profile_from_env() -> None:
    config = AppConfig.from_env(
        {
            "YUGIAI_SCORING_PROFILE": '{"pass_score": 0.5, "base_action_penalty": -0.2, "activation_score": -0.3, "visible_threat_removal_bonus": 1.5, "visible_monster_bonus": 0.1}'
        }
    )

    assert config.scoring_profile is not None
    assert config.scoring_profile.pass_score == 0.5
    assert config.scoring_profile.visible_monster_bonus == 0.1

    with pytest.raises(ValueError):
        AppConfig.from_env({"YUGIAI_SCORING_PROFILE": '{"visible_monster_bonus": -0.1}'})


def test_decision_point_can_hold_shared_models() -> None:
    decision_point = DecisionPoint(
        kind=DecisionKind.MAIN_PHASE_ACTION,
        scoring_profile=ScoringProfile(pass_score=0.5),
        trace=DecisionTrace(steps=(DecisionTraceStep("root", "Initial evaluation"),)),
    )

    assert decision_point.scoring_profile is not None
    assert decision_point.trace is not None
    assert decision_point.trace.to_text() == "root: Initial evaluation"
