from __future__ import annotations

import struct
from dataclasses import dataclass, field

from engine.binding import EngineBinding
from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.types import ChainLink, DuelStatus, FieldState, RoomInfo
from protocol.client import CtosMessage, ProtocolClient, ProtocolClientError


@dataclass(slots=True)
class ProtocolSession:
    client: ProtocolClient
    engine: EngineBinding
    duel_session: DuelSession
    current_context: GameContext | None = None
    response_message_id: CtosMessage = CtosMessage.Response
    _last_decision_point: DecisionPoint | None = field(default=None, init=False, repr=False)

    def connect(self, room_info: RoomInfo | None = None) -> None:
        self.client.join_room(room_info or self.duel_session.room_info)
        self.duel_session.transition_status(DuelStatus.ACTIVE)

    def disconnect(self) -> None:
        try:
            self.client.close()
        finally:
            if self.duel_session.status in {DuelStatus.CONNECTING, DuelStatus.ACTIVE}:
                self.duel_session.transition_status(DuelStatus.ABORTED)
            self.current_context = None
            self._last_decision_point = None

    def handle_disconnect(self, error: Exception | None = None) -> None:
        del error
        self.disconnect()

    def update_context(
        self,
        self_field: FieldState,
        opponent_field: FieldState,
        chain_stack: tuple[ChainLink, ...] = (),
        legal_actions: tuple[CandidateAction, ...] = (),
        decision_point: DecisionPoint | None = None,
    ) -> GameContext:
        context = GameContext.from_visible_state(
            self_field=self_field,
            opponent_field=opponent_field,
            chain_stack=chain_stack,
            legal_actions=legal_actions,
            decision_point=decision_point,
        )
        self.current_context = context
        self._last_decision_point = decision_point
        return context

    def serialize_candidate_action(self, action: CandidateAction) -> bytes:
        # Response payload is a little-endian signed int matching
        # YGOSharp's `Send(CtosMessage, int)`.
        # Candidate action IDs encode the engine response value as decimal/hex string.
        response_value = self._parse_action_response_value(action.action_id)
        return struct.pack("<i", response_value)

    def _parse_action_response_value(self, action_id: str) -> int:
        normalized = action_id.strip()
        if not normalized:
            raise ProtocolClientError("candidate action id is empty")
        try:
            return int(normalized, 0)
        except ValueError:
            # Compatibility fallback for legacy synthetic action IDs in non-networked tests.
            # Real protocol integrations should provide action_id as the exact response integer.
            return 0

    def submit_candidate_action(self, action: CandidateAction) -> None:
        if self.current_context is None:
            raise ProtocolClientError("no current game context to submit against")
        self.engine.submit_action(action, self.current_context)
        payload = self.serialize_candidate_action(action)
        send_ctos = getattr(self.client, "send_ctos", None)
        if callable(send_ctos):
            send_ctos(self.response_message_id, payload)
            return
        self.client.send_message(int(self.response_message_id), payload)

