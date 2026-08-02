from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DecisionTraceStep:
    label: str
    detail: str
    score: float | None = None

    def to_text(self) -> str:
        if self.score is None:
            return f"{self.label}: {self.detail}"
        return f"{self.label}: {self.detail} [score={self.score}]"


@dataclass(slots=True)
class DecisionTrace:
    steps: tuple[DecisionTraceStep, ...] = field(default_factory=tuple)

    def add_step(self, step: DecisionTraceStep) -> None:
        self.steps = (*self.steps, step)

    def to_text(self) -> str:
        return "\n".join(step.to_text() for step in self.steps)
