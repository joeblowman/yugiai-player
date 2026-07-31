from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from typing import Protocol

from engine.ocg_backend import OcgCoreEngineBackend
from models.candidate_action import CandidateAction
from models.game_context import GameContext


class EngineBackend(Protocol):
    def query_legal_actions(self, context: GameContext) -> Sequence[CandidateAction]:
        ...

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        ...

    def fork_context(self, context: GameContext) -> GameContext:
        ...


class EngineBindingError(RuntimeError):
    pass


class IllegalActionError(EngineBindingError):
    pass


class EngineBinding:
    def __init__(self, backend: EngineBackend | None = None) -> None:
        self._backend = backend if backend is not None else OcgCoreEngineBackend.try_create()

    def query_legal_actions(self, context: GameContext) -> list[CandidateAction]:
        if self._backend is None:
            return list(context.legal_actions)
        return list(self._backend.query_legal_actions(context))

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext:
        legal_actions = self.query_legal_actions(context)
        if legal_actions and action.action_id not in {
            candidate.action_id for candidate in legal_actions
        }:
            raise IllegalActionError(f"illegal action: {action.action_id}")

        if self._backend is None:
            return context

        updated_context = self._backend.submit_action(action, context)
        return context if updated_context is None else updated_context

    def fork_context(self, context: GameContext) -> GameContext:
        if self._backend is None:
            return deepcopy(context)
        return self._backend.fork_context(context)

    def register_native_context(self, context: GameContext, *, duel_handle: int) -> None:
        if self._backend is None:
            return
        bind_context = getattr(self._backend, "bind_context", None)
        if bind_context is None:
            return
        bind_context(context, duel_handle)

