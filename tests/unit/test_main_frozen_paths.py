from __future__ import annotations

import importlib
from pathlib import Path

import pytest

cli_main = importlib.import_module("cli.main")


def test_parse_connection_info_uses_staged_projectignis_deck_in_packaged_runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    runtime_dir = tmp_path / "ProjectIgnis" / "yugiai-player" / "_internal"
    deck_path = tmp_path / "ProjectIgnis" / "deck" / "contract-test.ydk"
    runtime_dir.mkdir(parents=True)
    deck_path.parent.mkdir(parents=True)
    deck_path.write_text("#main\n89631139\n", encoding="utf-8")

    monkeypatch.setenv("YUGIAI_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.setenv("YUGIAI_OUTPUT_DIR", str(tmp_path / "output"))
    isolated_cwd = tmp_path / "isolated"
    isolated_cwd.mkdir()
    monkeypatch.chdir(isolated_cwd)

    connection = cli_main.parse_connection_info(
        (
            "Host=127.0.0.1",
            "Port=7911",
            "HostInfo=",
            "Version=4961",
            "name=YugiAI",
            "DeckFile=decks/contract-test.ydk",
        )
    )

    assert connection.deck_selection == str(deck_path.resolve())


def test_parse_connection_info_keeps_deck_value_when_staged_deck_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    runtime_dir = tmp_path / "ProjectIgnis" / "yugiai-player" / "_internal"
    runtime_dir.mkdir(parents=True)

    monkeypatch.setenv("YUGIAI_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.setenv("YUGIAI_OUTPUT_DIR", str(tmp_path / "output"))

    connection = cli_main.parse_connection_info(
        (
            "Host=127.0.0.1",
            "Port=7911",
            "HostInfo=",
            "Version=4961",
            "name=YugiAI",
            "DeckFile=decks/missing.ydk",
        )
    )

    assert connection.deck_selection == "decks/missing.ydk"