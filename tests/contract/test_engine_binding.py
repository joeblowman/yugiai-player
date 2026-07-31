from __future__ import annotations

import ctypes

import pytest

from engine.binding import EngineBinding, IllegalActionError
from engine.ocg_backend import OcgCoreEngineBackend
from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType, CardRef, FieldState, Seat


def _make_context(*legal_actions: CandidateAction) -> GameContext:
    return GameContext(
        self_field=FieldState(
            hand=(CardRef(card_id=1001, controller=Seat.PLAYER_1, name="Self Card"),),
        ),
        opponent_field=FieldState(hand_count=1),
        legal_actions=legal_actions,
    )


def test_query_legal_actions_returns_context_actions_without_backend() -> None:
    legal_action = CandidateAction(action_id="summon-1", action_type=ActionType.SUMMON)
    context = _make_context(legal_action)

    binding = EngineBinding()

    assert binding.query_legal_actions(context) == [legal_action]


def test_submit_action_accepts_legal_action_without_backend() -> None:
    legal_action = CandidateAction(action_id="pass-1", action_type=ActionType.PASS)
    context = _make_context(legal_action)

    binding = EngineBinding()

    assert binding.submit_action(legal_action, context) is context


def test_submit_action_rejects_illegal_action_when_context_exposes_legal_actions() -> None:
    context = _make_context(CandidateAction(action_id="pass-1", action_type=ActionType.PASS))
    illegal_action = CandidateAction(action_id="attack-1", action_type=ActionType.ATTACK)

    binding = EngineBinding()

    with pytest.raises(IllegalActionError, match="illegal action: attack-1"):
        binding.submit_action(illegal_action, context)


class _FakeSymbol:
    def __init__(self, fn):
        self._fn = fn
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._fn(*args)


class _FakeLibrary:
    def __init__(self, symbols: dict[str, _FakeSymbol]) -> None:
        self._symbols = symbols

    def __getattr__(self, item: str):
        if item not in self._symbols:
            raise AttributeError(item)
        return self._symbols[item]


def test_ocg_backend_query_and_submit_call_real_ocg_symbols() -> None:
    calls: list[str] = []

    query_payload = ctypes.create_string_buffer(b"field")
    message_payload = ctypes.create_string_buffer(b"message")

    def _query_field(duel_ptr, length_ptr):
        del duel_ptr
        calls.append("OCG_DuelQueryField")
        length_ptr._obj.value = len(query_payload.raw)
        return ctypes.addressof(query_payload)

    def _set_response(duel_ptr, payload_ptr, payload_len):
        del duel_ptr, payload_ptr, payload_len
        calls.append("OCG_DuelSetResponse")

    def _process(duel_ptr):
        del duel_ptr
        calls.append("OCG_DuelProcess")
        return 0

    def _get_message(duel_ptr, length_ptr):
        del duel_ptr
        calls.append("OCG_DuelGetMessage")
        length_ptr._obj.value = len(message_payload.raw)
        return ctypes.addressof(message_payload)

    fake_library = _FakeLibrary(
        {
            "OCG_DuelQueryField": _FakeSymbol(_query_field),
            "OCG_DuelSetResponse": _FakeSymbol(_set_response),
            "OCG_DuelProcess": _FakeSymbol(_process),
            "OCG_DuelGetMessage": _FakeSymbol(_get_message),
        }
    )

    backend = OcgCoreEngineBackend(
        library_loader=lambda _: fake_library,
        library_path="fake-ocgcore",
    )
    binding = EngineBinding(backend=backend)

    legal_action = CandidateAction(action_id="pass-1", action_type=ActionType.PASS)
    context = _make_context(legal_action)
    binding.register_native_context(context, duel_handle=1234)

    queried_actions = binding.query_legal_actions(context)
    assert queried_actions == [legal_action]
    assert "OCG_DuelQueryField" in calls

    result = binding.submit_action(legal_action, context)
    assert result is context
    assert calls.count("OCG_DuelSetResponse") == 1
    assert calls.count("OCG_DuelProcess") == 1
    assert calls.count("OCG_DuelGetMessage") == 1


def test_engine_binding_defaults_to_passthrough_when_ocg_library_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "engine.ocg_backend.OcgCoreEngineBackend.try_create", classmethod(lambda cls: None)
    )

    legal_action = CandidateAction(action_id="summon-1", action_type=ActionType.SUMMON)
    context = _make_context(legal_action)

    binding = EngineBinding()

    assert binding.query_legal_actions(context) == [legal_action]