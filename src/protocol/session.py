from __future__ import annotations

import logging
import os
import struct
from dataclasses import dataclass, field
from pathlib import Path

from engine.binding import EngineBinding
from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.lobby_session import LobbyStatus
from models.room_connection_info import RoomConnectionInfo
from models.types import ChainLink, DuelStatus, FieldState, RoomInfo
from protocol.client import (
    CtosMessage,
    PlayerChange,
    ProtocolClient,
    ProtocolClientError,
    ProtocolMessage,
    StocMessage,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ProtocolSession:
    client: ProtocolClient
    engine: EngineBinding
    duel_session: DuelSession
    current_context: GameContext | None = None
    response_message_id: CtosMessage = CtosMessage.Response
    _last_decision_point: DecisionPoint | None = field(default=None, init=False, repr=False)
    _ready_sent: bool = field(default=False, init=False, repr=False)
    _start_sent: bool = field(default=False, init=False, repr=False)
    _deck_sent: bool = field(default=False, init=False, repr=False)
    _transport_closed: bool = field(default=False, init=False, repr=False)
    player_states: dict[int, PlayerChange] = field(default_factory=dict, init=False)

    def connect(self, room_info: RoomInfo | RoomConnectionInfo | None = None) -> None:
        connection_info = room_info or self.duel_session.room_info
        logger.info(
            "lobby connection starting session=%s host=%s port=%s",
            self.duel_session.session_id,
            connection_info.host,
            connection_info.port,
        )
        try:
            self.client.join_room(connection_info)
            logger.info("lobby connection established session=%s", self.duel_session.session_id)
            receive_message = getattr(self.client, "receive_message", None)
            if not callable(receive_message):
                # Compatibility for the existing in-duel client contract. Lobby-aware
                # transports expose receive_message and use the state machine below.
                self.duel_session.transition_status(DuelStatus.ACTIVE)
                logger.info(
                    "duel-start handoff completed session=%s status=%s",
                    self.duel_session.session_id,
                    self.duel_session.status.value,
                )
                return

            while self.duel_session.status is DuelStatus.CONNECTING:
                message = receive_message()
                if not self.handle_lobby_message(message):
                    return
        except Exception as error:
            # Keep the originating failure as the caller-visible reason even when closing
            # a partially established transport also fails.
            self._abort_pre_duel(str(error) or type(error).__name__)

    def handle_lobby_message(self, message: ProtocolMessage) -> bool:
        """Apply one server lobby message; return whether lobby processing should continue."""
        if message.stoc_message is StocMessage.ErrorMsg:
            self._abort_pre_duel(self._server_error_reason(message.payload))
            return False
        if message.stoc_message is StocMessage.LeaveGame:
            self._abort_pre_duel("room closed before duel start")
            return False
        if message.stoc_message is StocMessage.TypeChange:
            type_change = message.type_change
            assert type_change is not None
            self._handle_type_change(type_change.seat, is_host=type_change.is_host)
        elif message.stoc_message is StocMessage.HsPlayerChange:
            change = message.hs_player_change
            assert change is not None
            self._handle_player_change(change.seat, change.destination_seat, change.player_change)
            if (
                change.player_change is PlayerChange.Leave
                and change.seat == self.duel_session.lobby_session.seat
            ):
                self._abort_pre_duel("own seat removed before duel start")
                return False
        elif message.stoc_message is StocMessage.DuelStart:
            self.on_duel_start(message)
            return False
        return True

    def _handle_type_change(self, seat: int, *, is_host: bool) -> None:
        lobby = self.duel_session.lobby_session
        if lobby.lobby_status is LobbyStatus.ABORTED:
            return

        lobby.update_assignment(seat, is_host=is_host)
        if lobby.lobby_status is LobbyStatus.CONNECTING:
            lobby.transition_status(LobbyStatus.JOINED)
            logger.info(
                "lobby joined session=%s seat=%s host=%s",
                self.duel_session.session_id,
                seat,
                is_host,
            )

        if lobby.lobby_status is LobbyStatus.JOINED:
            if not self._deck_sent:
                self._send_lobby_deck_update()
                self._deck_sent = True
            lobby.transition_status(LobbyStatus.READY)

        if lobby.lobby_status is LobbyStatus.READY and not self._ready_sent:
            # Set the guard before sending so re-entrant or duplicate delivery cannot
            # emit a second ready frame. A send failure aborts the lobby in connect().
            self._ready_sent = True
            self.client.send_hs_ready()
            logger.info("automatic lobby ready sent session=%s", self.duel_session.session_id)
            lobby.transition_status(LobbyStatus.AWAITING_START)
            logger.info("awaiting duel start session=%s", self.duel_session.session_id)

        self._maybe_send_host_start()

    def _handle_player_change(
        self,
        seat: int,
        destination_seat: int | None,
        change: PlayerChange | None,
    ) -> None:
        if destination_seat is not None:
            previous_state = self.player_states.pop(seat, None)
            if previous_state is not None:
                self.player_states[destination_seat] = previous_state
            return
        if change is PlayerChange.Leave:
            self.player_states.pop(seat, None)
        elif change is not None:
            self.player_states[seat] = change

        self._maybe_send_host_start()

    def _maybe_send_host_start(self) -> None:
        lobby = self.duel_session.lobby_session
        if self._start_sent:
            return
        if lobby.lobby_status is not LobbyStatus.AWAITING_START:
            return
        if not lobby.is_host:
            return
        if not self._ready_sent:
            return

        own_seat = lobby.seat
        if own_seat is None:
            return
        if not any(
            seat != own_seat and state is PlayerChange.Ready
            for seat, state in self.player_states.items()
        ):
            return

        self._start_sent = True
        self.client.send_hs_start()
        logger.info("automatic lobby start sent session=%s", self.duel_session.session_id)

    def _send_lobby_deck_update(self) -> None:
        room_info = self.client.room_info
        if not isinstance(room_info, RoomConnectionInfo):
            raise ProtocolClientError("room connection info is required to send deck data")

        deck_path = _resolve_deck_path(room_info.deck_selection)
        main_and_extra, side = _parse_ydk(deck_path)
        if not main_and_extra:
            raise ProtocolClientError(f"deck file has no main/extra cards: {deck_path}")

        self.client.send_update_deck(main_and_extra, side)
        logger.info(
            "lobby deck update sent session=%s deck=%s main_extra=%s side=%s",
            self.duel_session.session_id,
            deck_path,
            len(main_and_extra),
            len(side),
        )

    def on_duel_start(self, message: ProtocolMessage) -> None:
        """Activate the duel after the completed lobby handshake."""
        del message
        self.duel_session.activate()
        logger.info(
            "duel-start handoff completed session=%s status=%s",
            self.duel_session.session_id,
            self.duel_session.status.value,
        )

    @staticmethod
    def _server_error_reason(payload: bytes) -> str:
        if len(payload) < 5:
            raise ProtocolClientError("malformed server lobby rejection")

        error_type = payload[0]
        error_code_offset = 4 if len(payload) >= 8 else 1
        error_code = struct.unpack_from("<I", payload, error_code_offset)[0]
        if error_type == 1:
            join_reasons = {
                0: "unable to join room",
                1: "invalid room password",
                2: "join refused",
            }
            detail = join_reasons.get(error_code, f"join error code {error_code}")
            return f"server rejected lobby join: {detail}"
        if error_type == 2:
            deck_reasons = {
                0: "deck validation failed",
                1: "banlist mismatch",
                2: "contains OCG-only cards",
                3: "contains TCG-only cards",
                4: "contains unknown cards",
                5: "invalid card count",
                6: "invalid main deck size",
                7: "invalid extra deck size",
                8: "invalid side deck size",
                9: "contains forbidden card types",
                10: "contains unofficial cards",
                11: "invalid deck size limits",
                12: "too many legend cards",
                13: "too many skill cards",
            }
            detail = deck_reasons.get(error_code, f"deck error code {error_code}")
            return f"server rejected submitted deck: {detail}"
        if error_type == 5 and len(payload) >= 8:
            client_major, client_minor, core_major, core_minor = payload[4:8]
            return (
                "server rejected lobby join: protocol version mismatch "
                f"(server expects client {client_major}.{client_minor} "
                f"core {core_major}.{core_minor})"
            )
        return f"server rejected lobby join: error type {error_type}, code {error_code}"

    def abort_lobby(self, failure_reason: str) -> None:
        """Abort any pre-duel lobby state with a caller-visible reason."""
        lobby = self.duel_session.lobby_session
        normalized_reason = failure_reason.strip() or "lobby session aborted"
        if lobby.lobby_status is not LobbyStatus.ABORTED:
            lobby.abort(normalized_reason)
            logger.error(
                "lobby aborted session=%s failure_reason=%s",
                self.duel_session.session_id,
                self._redact_room_password(normalized_reason),
            )
        if self.duel_session.status is DuelStatus.CONNECTING:
            self.duel_session.transition_status(DuelStatus.ABORTED)

    def _redact_room_password(self, value: str) -> str:
        room_info = self.duel_session.room_info
        if isinstance(room_info, RoomConnectionInfo) and room_info.room_password:
            return value.replace(room_info.room_password, "[REDACTED]")
        return value

    def _close_transport(self) -> None:
        if self._transport_closed:
            return
        # Set the guard first so even a failing close remains idempotent. A cleanup
        # failure must never replace the original lobby failure reason.
        self._transport_closed = True
        try:
            self.client.close()
        except Exception:
            pass

    def _abort_pre_duel(self, failure_reason: str) -> None:
        self.abort_lobby(failure_reason)
        self._close_transport()
        self.current_context = None
        self._last_decision_point = None
    def disconnect(self) -> None:
        if self.duel_session.status is DuelStatus.CONNECTING:
            self._abort_pre_duel("lobby session disconnected before duel start")
            return

        self._close_transport()
        if self.duel_session.status is DuelStatus.ACTIVE:
            self.duel_session.transition_status(DuelStatus.ABORTED)
        self.current_context = None
        self._last_decision_point = None

    def handle_disconnect(self, error: Exception | None = None) -> None:
        if self.duel_session.status is DuelStatus.CONNECTING:
            reason = (
                str(error).strip() if error is not None else "connection lost before duel start"
            )
            self._abort_pre_duel(reason or type(error).__name__)
            return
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


def _resolve_deck_path(selection: str) -> Path:
    text = selection.strip()
    if not text:
        raise ProtocolClientError("deck selection is required")

    candidates: list[Path] = []
    raw = Path(text)
    if raw.suffix.casefold() == ".ydk" or raw.is_absolute() or "/" in text or "\\" in text:
        candidates.append(raw)
    else:
        named = f"{text}.ydk"
        candidates.append(Path("deck") / named)
        candidates.append(Path(text))

    host_binary = os.getenv("YUGIAI_EDOPRO_BINARY")
    if host_binary:
        host_parent = Path(host_binary).expanduser().resolve().parent
        candidates.append(host_parent / "deck" / (raw.name if raw.suffix else f"{text}.ydk"))

    workspace_root = Path(__file__).resolve().parents[3]
    candidates.append(
        workspace_root / "ProjectIgnis" / "deck" / (raw.name if raw.suffix else f"{text}.ydk")
    )

    for candidate in candidates:
        resolved = candidate.expanduser()
        if resolved.is_file():
            return resolved
    rendered = ", ".join(str(path) for path in candidates)
    raise ProtocolClientError(
        f"unable to locate deck file for selection '{selection}' (tried: {rendered})"
    )


def _parse_ydk(deck_path: Path) -> tuple[list[int], list[int]]:
    main_and_extra: list[int] = []
    side: list[int] = []
    in_side = False

    try:
        lines = deck_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as error:
        raise ProtocolClientError(f"failed to read deck file {deck_path}: {error}") from error

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if line.casefold() == "!side":
            in_side = True
            continue
        if line.startswith("#"):
            continue
        try:
            code = int(line)
        except ValueError as error:
            raise ProtocolClientError(f"invalid deck entry '{line}' in {deck_path}") from error
        if code <= 0:
            raise ProtocolClientError(f"invalid deck code '{line}' in {deck_path}")
        if in_side:
            side.append(code)
        else:
            main_and_extra.append(code)

    return main_and_extra, side
