from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(slots=True)
class ScoringProfile:
    """Tunable heuristic weights used by the smart action planner.

    The defaults match the existing scoring behavior so the new profile can be
    introduced without changing the current ranking contract.
    """

    pass_score: float = 0.0
    base_action_penalty: float = -0.05
    activation_score: float = -0.1
    visible_threat_removal_bonus: float = 2.0
    visible_monster_bonus: float = 0.25

    def __post_init__(self) -> None:
        values = {
            "pass_score": self.pass_score,
            "base_action_penalty": self.base_action_penalty,
            "activation_score": self.activation_score,
            "visible_threat_removal_bonus": self.visible_threat_removal_bonus,
            "visible_monster_bonus": self.visible_monster_bonus,
        }
        for name, value in values.items():
            if value != value:
                raise ValueError(f"{name} must be a finite number")
            if name in {"visible_monster_bonus"} and value < 0:
                raise ValueError(f"{name} must be non-negative")

    @classmethod
    def from_dict(cls, values: Mapping[str, object]) -> "ScoringProfile":
        payload = {key: float(values[key]) for key in cls.__dataclass_fields__ if key in values}
        return cls(**payload)

    def to_dict(self) -> dict[str, float]:
        return {
            "pass_score": self.pass_score,
            "base_action_penalty": self.base_action_penalty,
            "activation_score": self.activation_score,
            "visible_threat_removal_bonus": self.visible_threat_removal_bonus,
            "visible_monster_bonus": self.visible_monster_bonus,
        }
