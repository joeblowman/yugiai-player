from __future__ import annotations

import importlib
import sys
from collections.abc import Sequence

import pytest

frozen_main = importlib.import_module("cli.frozen_main")

_VALID_ARGS = (
    "Host=192.0.2.25",
    "Port=7911",
    "HostInfo=lan-room-password",
    "Version=4961",
    "name=YugiAI",
    "Deck=contract-test",
)


def _invoke_frozen(argv: Sequence[str]) -> int:
    try:
        return frozen_main.main(argv)
    except SystemExit as error:
        return error.code if isinstance(error.code, int) else 1


def test_frozen_wrapper_preserves_key_value_cli_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepare_calls: list[str] = []
    real_parse_connection_info = frozen_main.cli_main.parse_connection_info

    def parse_only_run(argv: Sequence[str] | None = None) -> int:
        real_parse_connection_info(argv)
        return 0

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(frozen_main, "_prepare_frozen_runtime", lambda: prepare_calls.append("prepared"))
    monkeypatch.setattr(frozen_main.cli_main, "run", parse_only_run)

    exit_code = _invoke_frozen(_VALID_ARGS)

    assert exit_code == 0
    assert prepare_calls == ["prepared"]


def test_frozen_wrapper_rejects_invalid_argument_with_non_zero_exit(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    prepare_calls: list[str] = []
    real_parse_connection_info = frozen_main.cli_main.parse_connection_info

    def parse_only_run(argv: Sequence[str] | None = None) -> int:
        real_parse_connection_info(argv)
        return 0

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(frozen_main, "_prepare_frozen_runtime", lambda: prepare_calls.append("prepared"))
    monkeypatch.setattr(frozen_main.cli_main, "run", parse_only_run)

    exit_code = _invoke_frozen(("Host=192.0.2.25", "Port=7911", "not-a-key-value"))
    error_output = capsys.readouterr().err.lower()

    assert exit_code != 0
    assert "invalid launch argument" in error_output
    assert prepare_calls == ["prepared"]


def test_frozen_wrapper_rejects_missing_required_arguments_with_non_zero_exit(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    prepare_calls: list[str] = []
    real_parse_connection_info = frozen_main.cli_main.parse_connection_info

    def parse_only_run(argv: Sequence[str] | None = None) -> int:
        real_parse_connection_info(argv)
        return 0

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(frozen_main, "_prepare_frozen_runtime", lambda: prepare_calls.append("prepared"))
    monkeypatch.setattr(frozen_main.cli_main, "run", parse_only_run)

    exit_code = _invoke_frozen(("Port=7911", "Version=4961", "name=YugiAI", "Deck=Blue-Eyes"))
    error_output = capsys.readouterr().err.lower()

    assert exit_code != 0
    assert "missing required argument" in error_output
    assert "host" in error_output
    assert prepare_calls == ["prepared"]