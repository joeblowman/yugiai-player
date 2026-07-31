from __future__ import annotations

import ctypes
import os
from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import dataclass, field

from models.candidate_action import CandidateAction
from models.game_context import GameContext

_DEFAULT_LIBRARY_CANDIDATES = (
    "ocgcore",
    "libocgcore.so",
    "libocgcore.dylib",
    "ocgcore.dll",
)


class OcgCoreBackendError(RuntimeError):
    pass


@dataclass(slots=True)
class _ContextState:
    duel_handle: int
    response_history: list[bytes] = field(default_factory=list)


@dataclass(slots=True)
class _OcgApi:
    create_duel: Callable[..., int] | None
    destroy_duel: Callable[..., None] | None
    process_duel: Callable[..., int]
    get_message: Callable[..., int]
    set_response: Callable[..., None]
    query_field: Callable[..., int]


class OcgCoreEngineBackend:
    def __init__(
        self,
        *,
        library_path: str | None = None,
        library_loader: Callable[[str], object] = ctypes.CDLL,
        legal_action_decoder: (
            Callable[[bytes, GameContext], Sequence[CandidateAction]] | None
        ) = None,
        action_encoder: Callable[[CandidateAction, GameContext], bytes] | None = None,
        context_updater: Callable[[GameContext, bytes], GameContext | None] | None = None,
        duel_options_factory: Callable[[], object] | None = None,
        library_candidates: Sequence[str] = _DEFAULT_LIBRARY_CANDIDATES,
    ) -> None:
        self._library = self._load_library(
            library_path=library_path,
            library_loader=library_loader,
            library_candidates=library_candidates,
        )
        self._api = self._bind_api(self._library)
        self._legal_action_decoder = legal_action_decoder
        self._action_encoder = action_encoder
        self._context_updater = context_updater
        self._duel_options_factory = duel_options_factory
        self._state_by_context: dict[int, _ContextState] = {}
        self._owned_duel_handles: set[int] = set()

    @classmethod
    def try_create(cls) -> OcgCoreEngineBackend | None:
        try:
            return cls()
        except OcgCoreBackendError:
            return None

    def bind_context(self, context: GameContext, duel_handle: int) -> None:
        self._state_by_context[id(context)] = _ContextState(duel_handle=int(duel_handle))

    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        state = self._state_by_context.get(id(context))
        if state is None:
            return tuple(context.legal_actions)

        if self._legal_action_decoder is None:
            self._query_field_payload(state.duel_handle)
            return tuple(context.legal_actions)

        payload = self._query_field_payload(state.duel_handle)
        return tuple(self._legal_action_decoder(payload, context))

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext:
        state = self._state_by_context.get(id(context))
        if state is None:
            return context

        encoded_action = self._encode_action(action, context)
        payload_buffer: ctypes.Array[ctypes.c_char] | None = None
        payload_pointer = ctypes.c_void_p()
        if encoded_action:
            payload_buffer = ctypes.create_string_buffer(encoded_action)
            payload_pointer = ctypes.cast(payload_buffer, ctypes.c_void_p)

        self._api.set_response(
            ctypes.c_void_p(state.duel_handle), payload_pointer, len(encoded_action)
        )
        self._api.process_duel(ctypes.c_void_p(state.duel_handle))
        state.response_history.append(encoded_action)

        message_payload = self._read_message_payload(state.duel_handle)
        if self._context_updater is None:
            return context

        updated_context = self._context_updater(context, message_payload)
        if updated_context is None:
            return context

        self._state_by_context[id(updated_context)] = _ContextState(
            duel_handle=state.duel_handle,
            response_history=list(state.response_history),
        )
        return updated_context

    def fork_context(self, context: GameContext) -> GameContext:
        forked_context = deepcopy(context)
        state = self._state_by_context.get(id(context))
        if state is None:
            return forked_context

        forked_duel_handle = self._create_forked_duel_handle()
        if forked_duel_handle is None:
            return forked_context

        for encoded_action in state.response_history:
            payload_buffer: ctypes.Array[ctypes.c_char] | None = None
            payload_pointer = ctypes.c_void_p()
            if encoded_action:
                payload_buffer = ctypes.create_string_buffer(encoded_action)
                payload_pointer = ctypes.cast(payload_buffer, ctypes.c_void_p)
            self._api.set_response(
                ctypes.c_void_p(forked_duel_handle), payload_pointer, len(encoded_action)
            )
            self._api.process_duel(ctypes.c_void_p(forked_duel_handle))

        self._state_by_context[id(forked_context)] = _ContextState(
            duel_handle=forked_duel_handle,
            response_history=list(state.response_history),
        )
        return forked_context

    def close(self) -> None:
        if self._api.destroy_duel is None:
            self._owned_duel_handles.clear()
            return
        for duel_handle in tuple(self._owned_duel_handles):
            self._api.destroy_duel(ctypes.c_void_p(duel_handle))
            self._owned_duel_handles.discard(duel_handle)

    def _create_forked_duel_handle(self) -> int | None:
        if self._api.create_duel is None or self._duel_options_factory is None:
            return None

        out_duel = ctypes.c_void_p()
        duel_options = self._duel_options_factory()
        status = self._api.create_duel(ctypes.byref(out_duel), ctypes.byref(duel_options))
        if status != 0 or not out_duel.value:
            return None
        duel_handle = int(out_duel.value)
        self._owned_duel_handles.add(duel_handle)
        return duel_handle

    def _query_field_payload(self, duel_handle: int) -> bytes:
        payload_length = ctypes.c_uint32(0)
        payload_pointer = self._api.query_field(
            ctypes.c_void_p(duel_handle), ctypes.byref(payload_length)
        )
        if not payload_pointer or payload_length.value == 0:
            return b""
        return ctypes.string_at(payload_pointer, payload_length.value)

    def _read_message_payload(self, duel_handle: int) -> bytes:
        payload_length = ctypes.c_uint32(0)
        payload_pointer = self._api.get_message(
            ctypes.c_void_p(duel_handle), ctypes.byref(payload_length)
        )
        if not payload_pointer or payload_length.value == 0:
            return b""
        return ctypes.string_at(payload_pointer, payload_length.value)

    def _encode_action(self, action: CandidateAction, context: GameContext) -> bytes:
        if self._action_encoder is not None:
            return self._action_encoder(action, context)
        return action.action_id.encode("utf-8")

    def _load_library(
        self,
        *,
        library_path: str | None,
        library_loader: Callable[[str], object],
        library_candidates: Sequence[str],
    ) -> object:
        explicit_path = library_path or os.getenv("YUGIAI_OCGCORE_LIB")
        if explicit_path:
            try:
                return library_loader(explicit_path)
            except OSError as error:
                raise OcgCoreBackendError(
                    f"unable to load ocgcore library from {explicit_path!r}"
                ) from error

        last_error: OSError | None = None
        for candidate in library_candidates:
            try:
                return library_loader(candidate)
            except OSError as error:
                last_error = error

        raise OcgCoreBackendError("unable to locate ocgcore library") from last_error

    def _bind_api(self, library: object) -> _OcgApi:
        create_duel = self._bind_symbol(library, "OCG_CreateDuel", required=False)
        if create_duel is not None:
            create_duel.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
            create_duel.restype = ctypes.c_int

        destroy_duel = self._bind_symbol(library, "OCG_DestroyDuel", required=False)
        if destroy_duel is not None:
            destroy_duel.argtypes = [ctypes.c_void_p]
            destroy_duel.restype = None

        process_duel = self._bind_symbol(library, "OCG_DuelProcess")
        process_duel.argtypes = [ctypes.c_void_p]
        process_duel.restype = ctypes.c_int

        get_message = self._bind_symbol(library, "OCG_DuelGetMessage")
        get_message.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        get_message.restype = ctypes.c_void_p

        set_response = self._bind_symbol(library, "OCG_DuelSetResponse")
        set_response.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
        set_response.restype = None

        query_field = self._bind_symbol(library, "OCG_DuelQueryField")
        query_field.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        query_field.restype = ctypes.c_void_p

        return _OcgApi(
            create_duel=create_duel,
            destroy_duel=destroy_duel,
            process_duel=process_duel,
            get_message=get_message,
            set_response=set_response,
            query_field=query_field,
        )

    def _bind_symbol(
        self, library: object, symbol_name: str, *, required: bool = True
    ) -> Callable[..., object] | None:
        try:
            return getattr(library, symbol_name)
        except AttributeError as error:
            if not required:
                return None
            raise OcgCoreBackendError(f"ocgcore symbol not found: {symbol_name}") from error
