from __future__ import annotations

import importlib
from pathlib import Path

import pytest

host_launcher = importlib.import_module("cli.host_launcher")


def _make_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("binary", encoding="utf-8")
    path.chmod(path.stat().st_mode | 0o111)
    return path


def test_resolve_host_binary_uses_staged_projectignis_override(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    staged_binary = _make_executable(tmp_path / "staged" / "ProjectIgnis" / "ygopro.exe")
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(staged_binary))
    monkeypatch.setattr(host_launcher, "_workspace_root", lambda: tmp_path / "workspace")

    assert host_launcher._resolve_host_binary() == staged_binary


def test_resolve_host_binary_prefers_workspace_projectignis_before_build_outputs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    workspace_root = tmp_path / "workspace"
    projectignis_binary = _make_executable(workspace_root / "ProjectIgnis" / "ygopro")
    _make_executable(workspace_root / "edopro-yugiai" / "build" / "ygopro")
    monkeypatch.delenv("YUGIAI_EDOPRO_BINARY", raising=False)
    monkeypatch.setattr(host_launcher, "_workspace_root", lambda: workspace_root)
    monkeypatch.setattr(host_launcher.shutil, "which", lambda _name: None)

    assert host_launcher._resolve_host_binary() == projectignis_binary


def test_resolve_host_binary_uses_packaged_projectignis_from_runtime_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    runtime_dir = tmp_path / "ProjectIgnis" / "yugiai-player" / "_internal"
    runtime_dir.mkdir(parents=True)
    staged_binary = _make_executable(tmp_path / "ProjectIgnis" / "ygopro.exe")

    monkeypatch.delenv("YUGIAI_EDOPRO_BINARY", raising=False)
    monkeypatch.setenv("YUGIAI_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.setenv("YUGIAI_OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setattr(host_launcher, "_workspace_root", lambda: tmp_path / "workspace")
    monkeypatch.setattr(host_launcher.shutil, "which", lambda _name: None)

    assert host_launcher._resolve_host_binary() == staged_binary


def test_resolve_host_binary_reports_frozen_layout_candidates_when_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    workspace_root = tmp_path / "workspace"
    runtime_dir = tmp_path / "bundle"
    runtime_dir.mkdir(parents=True)

    monkeypatch.delenv("YUGIAI_EDOPRO_BINARY", raising=False)
    monkeypatch.setenv("YUGIAI_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.setenv("YUGIAI_OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setattr(host_launcher, "_workspace_root", lambda: workspace_root)
    monkeypatch.setattr(host_launcher, "is_packaged_runtime", lambda: True)
    monkeypatch.setattr(host_launcher.shutil, "which", lambda _name: None)

    with pytest.raises(host_launcher.HostLaunchError, match="bundled ygopro\.exe") as error:
        host_launcher._resolve_host_binary()

    rendered = str(error.value)
    assert "self-host startup" in rendered
    assert "searched:" in rendered


def test_start_host_process_reports_dll_hint_on_subprocess_startup_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _make_executable(tmp_path / "staged" / "ProjectIgnis" / "ygopro.exe")
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    def fake_popen(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise OSError("startup failed")

    monkeypatch.setattr(host_launcher.subprocess, "Popen", fake_popen)

    with pytest.raises(host_launcher.HostLaunchError, match="unexpected subprocess startup error") as error:
        host_launcher.launch_host_process(
            host_launcher.RoomHostConfig(
                host="127.0.0.1",
                port=7911,
                room_name="[AI] Room",
                room_password="",
                protocol_version=13,
            )
        )

    rendered = str(error.value)
    assert "ocgcore.dll" in rendered
    assert "command=" in rendered