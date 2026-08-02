from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import pytest

frozen_main = importlib.import_module("cli.frozen_main")


def test_non_frozen_wrapper_delegates_without_runtime_mutation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    delegated: list[tuple[str, ...] | None] = []
    starting_cwd = tmp_path / "start"
    starting_cwd.mkdir()
    monkeypatch.chdir(starting_cwd)
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.delenv("YUGIAI_OUTPUT_DIR", raising=False)
    monkeypatch.delenv("YUGIAI_LOG_FILE", raising=False)
    monkeypatch.delenv("YUGIAI_RUNTIME_DIR", raising=False)

    def fake_run(argv: object) -> int:
        delegated.append(tuple(argv) if argv is not None else None)
        assert Path.cwd() == starting_cwd
        assert "YUGIAI_OUTPUT_DIR" not in os.environ
        assert "YUGIAI_LOG_FILE" not in os.environ
        assert "YUGIAI_RUNTIME_DIR" not in os.environ
        return 17

    monkeypatch.setattr(frozen_main.cli_main, "run", fake_run)

    assert frozen_main.main(("Host=127.0.0.1",)) == 17
    assert delegated == [("Host=127.0.0.1",)]


def test_frozen_wrapper_normalizes_runtime_before_delegating(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    delegated: list[tuple[str, ...] | None] = []
    redirected_logs: list[Path] = []
    executable_dir = tmp_path / "dist"
    runtime_dir = tmp_path / "bundle"
    output_root = tmp_path / "local-app-data"
    executable_dir.mkdir()
    runtime_dir.mkdir()
    output_root.mkdir()
    (runtime_dir / "ygopro.exe").write_text("binary", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(runtime_dir), raising=False)
    monkeypatch.setattr(sys, "executable", str(executable_dir / "yugiai-player.exe"), raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(output_root))
    monkeypatch.delenv("YUGIAI_EDOPRO_BINARY", raising=False)

    def fake_redirect(log_file: Path) -> None:
        redirected_logs.append(log_file)

    def fake_run(argv: object) -> int:
        delegated.append(tuple(argv) if argv is not None else None)
        assert Path.cwd() == executable_dir
        assert os.environ["YUGIAI_RUNTIME_DIR"] == str(runtime_dir)
        assert os.environ["YUGIAI_OUTPUT_DIR"] == str(output_root / "yugiai-player")
        assert os.environ["YUGIAI_LOG_FILE"] == str(output_root / "yugiai-player" / "logs" / "yugiai-player.log")
        assert os.environ["YUGIAI_EDOPRO_BINARY"] == str(runtime_dir / "ygopro.exe")
        return 0

    monkeypatch.setattr(frozen_main, "_redirect_standard_streams", fake_redirect)
    monkeypatch.setattr(frozen_main.cli_main, "run", fake_run)

    assert frozen_main.main(("Host=127.0.0.1", "Port=7911")) == 0
    assert delegated == [("Host=127.0.0.1", "Port=7911")]
    assert redirected_logs == [output_root / "yugiai-player" / "logs" / "yugiai-player.log"]