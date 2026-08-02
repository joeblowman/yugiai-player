from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import pytest

frozen_main = importlib.import_module("cli.frozen_main")


def _make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("binary", encoding="utf-8")
    path.chmod(path.stat().st_mode | 0o111)
    return path


def test_resolve_runtime_dir_prefers_meipass(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    executable_dir = tmp_path / "dist"
    runtime_dir = tmp_path / "bundle"
    executable_dir.mkdir()
    runtime_dir.mkdir()
    monkeypatch.setattr(sys, "_MEIPASS", str(runtime_dir), raising=False)

    assert frozen_main._resolve_runtime_dir(executable_dir) == runtime_dir.resolve()


def test_maybe_set_host_binary_override_uses_staged_projectignis_binary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    executable_dir = tmp_path / "dist"
    runtime_dir = tmp_path / "bundle"
    executable_dir.mkdir()
    runtime_dir.mkdir()
    staged_binary = _make_executable(executable_dir / "ProjectIgnis" / "ygopro.exe")
    monkeypatch.delenv("YUGIAI_EDOPRO_BINARY", raising=False)

    frozen_main._maybe_set_host_binary_override(executable_dir, runtime_dir)

    assert os.environ["YUGIAI_EDOPRO_BINARY"] == str(staged_binary)


def test_main_prepares_frozen_runtime_before_delegating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call_order: list[str] = []

    monkeypatch.setattr(frozen_main, "_is_frozen_runtime", lambda: True)

    def fake_prepare() -> None:
        call_order.append("prepare")

    def fake_run(argv: object) -> int:
        call_order.append("delegate")
        assert argv == ("Host=127.0.0.1",)
        return 29

    monkeypatch.setattr(frozen_main, "_prepare_frozen_runtime", fake_prepare)
    monkeypatch.setattr(frozen_main.cli_main, "run", fake_run)

    assert frozen_main.main(("Host=127.0.0.1",)) == 29
    assert call_order == ["prepare", "delegate"]


def test_main_returns_130_on_keyboard_interrupt_like_cli_main(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(frozen_main, "_is_frozen_runtime", lambda: False)

    def fake_run(argv: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(frozen_main.cli_main, "run", fake_run)

    assert frozen_main.main(("Host=127.0.0.1",)) == 130


def test_validate_frozen_launch_inputs_reports_missing_self_host_binary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    executable_dir = tmp_path / "dist"
    runtime_dir = tmp_path / "bundle"
    executable_dir.mkdir()
    runtime_dir.mkdir()
    monkeypatch.setattr(frozen_main, "_resolve_executable_dir", lambda: executable_dir)
    monkeypatch.setattr(frozen_main, "_resolve_runtime_dir", lambda _dir: runtime_dir)
    monkeypatch.delenv("YUGIAI_EDOPRO_BINARY", raising=False)

    with pytest.raises(FileNotFoundError, match="missing bundled ygopro\.exe") as error:
        frozen_main._validate_frozen_launch_inputs(("Host=self", "Deck=contract-test"))

    assert "self-host startup" in str(error.value)


def test_validate_frozen_launch_inputs_reports_missing_runtime_dlls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    executable_dir = tmp_path / "dist"
    runtime_dir = tmp_path / "bundle"
    executable_dir.mkdir()
    runtime_dir.mkdir()
    _make_executable(runtime_dir / "ygopro.exe")
    monkeypatch.setattr(frozen_main, "_resolve_executable_dir", lambda: executable_dir)
    monkeypatch.setattr(frozen_main, "_resolve_runtime_dir", lambda _dir: runtime_dir)
    monkeypatch.delenv("YUGIAI_EDOPRO_BINARY", raising=False)

    with pytest.raises(FileNotFoundError, match="missing bundled DLLs") as error:
        frozen_main._validate_frozen_launch_inputs(("Host=self", "Deck=contract-test"))

    assert "ocgcore.dll" in str(error.value)


def test_validate_frozen_launch_inputs_reports_missing_packaged_deck_data(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    executable_dir = tmp_path / "dist"
    runtime_dir = tmp_path / "bundle"
    executable_dir.mkdir()
    runtime_dir.mkdir()
    _make_executable(runtime_dir / "ygopro.exe")
    (runtime_dir / "ocgcore.dll").write_text("binary", encoding="utf-8")
    monkeypatch.setattr(frozen_main, "_resolve_executable_dir", lambda: executable_dir)
    monkeypatch.setattr(frozen_main, "_resolve_runtime_dir", lambda _dir: runtime_dir)
    monkeypatch.delenv("YUGIAI_EDOPRO_BINARY", raising=False)

    with pytest.raises(FileNotFoundError, match="missing deck/runtime data") as error:
        frozen_main._validate_frozen_launch_inputs(("Host=self", "Deck=contract-test"))

    assert "contract-test" in str(error.value)