from __future__ import annotations

from dataclasses import dataclass

import pytest

from cli.bot_loop import BotDecisionLoop
from engine.binding import EngineBinding
from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.types import (
    ActionType,
    CardRef,
    DecisionKind,
    DuelPhase,
    FieldState,
    RoomInfo,
    Seat,
    TurnOwner,
)
from protocol.session import ProtocolSession


def _card(
    card_id: int,
    *,
    controller: Seat,
    location: str,
    sequence: int | None = None,
    name: str | None = None,
    face_down: bool = False,
) -> CardRef:
    return CardRef(
        card_id=card_id,
        controller=controller,
        location=location,
        sequence=sequence,
        name=name,
        face_down=face_down,
    )


class _StubClient:
    def __init__(self) -> None:
        self.sent_messages: list[tuple[int, bytes]] = []

    def join_room(self, room_info: RoomInfo | None = None) -> None:
        del room_info

    def close(self) -> None:
        pass

    def send_message(self, message_id: int, payload: bytes = b"") -> None:
        self.sent_messages.append((message_id, payload))


@dataclass(slots=True)
class DecisionScenario:
    name: str
    decision_kind: DecisionKind
    self_field: FieldState
    opponent_field: FieldState
    legal_actions: tuple[CandidateAction, ...]
    expected_action_id: str


class _ScenarioBackend:
    def __init__(self, legal_actions: tuple[CandidateAction, ...]) -> None:
        self.legal_actions = legal_actions
        self.submitted_actions: list[str] = []

    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        del context
        return self.legal_actions

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        del context
        self.submitted_actions.append(action.action_id)
        return None

    def fork_context(self, context: GameContext) -> GameContext:
        return context


def _make_session(backend: _ScenarioBackend) -> ProtocolSession:
    duel_session = DuelSession(
        session_id="session-quality",
        room_info=RoomInfo(host="127.0.0.1", port=7911, room_name="quality-room"),
        seat=Seat.PLAYER_1,
        phase=DuelPhase.MAIN1,
        turn_owner=TurnOwner.SELF,
    )
    return ProtocolSession(
        client=_StubClient(),
        engine=EngineBinding(backend=backend),
        duel_session=duel_session,
    )


def _run_single_decision_scenario(scenario: DecisionScenario) -> CandidateAction:
    backend = _ScenarioBackend(scenario.legal_actions)
    session = _make_session(backend)
    loop = BotDecisionLoop(session=session)
    decision_point = DecisionPoint(kind=scenario.decision_kind)

    def context_provider(current_decision_point: DecisionPoint) -> GameContext:
        return session.update_context(
            self_field=scenario.self_field,
            opponent_field=scenario.opponent_field,
            decision_point=current_decision_point,
        )

    submitted_actions = loop.run((decision_point,), context_provider)

    assert len(submitted_actions) == 1
    assert backend.submitted_actions == [submitted_actions[0].action_id]
    return submitted_actions[0]


@pytest.mark.parametrize(
    ("scenario"),
    (
        DecisionScenario(
            name="uses visible threat removal instead of passing",
            decision_kind=DecisionKind.MAIN_PHASE_ACTION,
            self_field=FieldState(
                hand=(
                    _card(
                        12580477,
                        controller=Seat.PLAYER_1,
                        location="HAND",
                        name="Raigeki",
                    ),
                ),
                hand_count=1,
            ),
            opponent_field=FieldState(
                monster_zones=(
                    _card(
                        89631139,
                        controller=Seat.PLAYER_2,
                        location="MONSTER",
                        sequence=0,
                        name="Blue-Eyes White Dragon",
                    ),
                    _card(
                        46986414,
                        controller=Seat.PLAYER_2,
                        location="MONSTER",
                        sequence=1,
                        name="Dark Magician",
                    ),
                ),
            ),
            legal_actions=(
                CandidateAction(action_id="pass", action_type=ActionType.PASS),
                CandidateAction(
                    action_id="activate-raigeki",
                    action_type=ActionType.ACTIVATE,
                    source_card=_card(
                        12580477,
                        controller=Seat.PLAYER_1,
                        location="HAND",
                        name="Raigeki",
                    ),
                ),
            ),
            expected_action_id="activate-raigeki",
        ),
        DecisionScenario(
            name="chooses mirror force over a worse chain pass",
            decision_kind=DecisionKind.CHAIN_RESPONSE,
            self_field=FieldState(
                spell_trap_zones=(
                    _card(
                        44095762,
                        controller=Seat.PLAYER_1,
                        location="SPELL_TRAP",
                        sequence=2,
                        name="Mirror Force",
                    ),
                ),
                face_down_count=1,
            ),
            opponent_field=FieldState(
                monster_zones=(
                    _card(
                        74677422,
                        controller=Seat.PLAYER_2,
                        location="MONSTER",
                        sequence=0,
                        name="Elemental HERO Neos",
                    ),
                ),
            ),
            legal_actions=(
                CandidateAction(action_id="chain-pass", action_type=ActionType.PASS),
                CandidateAction(
                    action_id="activate-mirror-force",
                    action_type=ActionType.ACTIVATE,
                    source_card=_card(
                        44095762,
                        controller=Seat.PLAYER_1,
                        location="SPELL_TRAP",
                        sequence=2,
                        name="Mirror Force",
                    ),
                ),
            ),
            expected_action_id="activate-mirror-force",
        ),
        DecisionScenario(
            name="prefers a summon over passing when it improves the board",
            decision_kind=DecisionKind.MAIN_PHASE_ACTION,
            self_field=FieldState(
                hand=(
                    _card(
                        10000010,
                        controller=Seat.PLAYER_1,
                        location="HAND",
                        name="Guardian",
                    ),
                ),
                hand_count=1,
            ),
            opponent_field=FieldState(
                monster_zones=(
                    _card(
                        89631139,
                        controller=Seat.PLAYER_2,
                        location="MONSTER",
                        sequence=0,
                        name="Blue-Eyes White Dragon",
                    ),
                ),
            ),
            legal_actions=(
                CandidateAction(action_id="pass", action_type=ActionType.PASS),
                CandidateAction(
                    action_id="summon-guardian",
                    action_type=ActionType.SUMMON,
                    source_card=_card(
                        10000010,
                        controller=Seat.PLAYER_1,
                        location="HAND",
                        name="Guardian",
                    ),
                ),
            ),
            expected_action_id="summon-guardian",
        ),
    ),
    ids=lambda scenario: scenario.name,
)
def test_bot_selects_the_favorable_action_across_sample_decision_points(
    scenario: DecisionScenario,
) -> None:
    selected_action = _run_single_decision_scenario(scenario)

    assert selected_action.action_id == scenario.expected_action_id


def test_bot_still_selects_a_legal_action_when_no_option_has_clear_upside() -> None:
    legal_actions = (
        CandidateAction(action_id="pass", action_type=ActionType.PASS),
        CandidateAction(
            action_id="activate-unknown",
            action_type=ActionType.ACTIVATE,
            source_card=_card(
                99999999,
                controller=Seat.PLAYER_1,
                location="HAND",
                name="Unmapped Combo Card",
            ),
        ),
    )
    scenario = DecisionScenario(
        name="no clear upside",
        decision_kind=DecisionKind.MAIN_PHASE_ACTION,
        self_field=FieldState(hand=(legal_actions[1].source_card,), hand_count=1),
        opponent_field=FieldState(hand_count=2, face_down_count=2),
        legal_actions=legal_actions,
        expected_action_id="pass",
    )

    selected_action = _run_single_decision_scenario(scenario)

    assert selected_action.action_id in {action.action_id for action in legal_actions}
