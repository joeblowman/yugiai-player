from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest


def _execute_windows_spec(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    spec_path = (
        Path(__file__).resolve().parents[2]
        / "packaging"
        / "windows"
        / "yugiai-player.spec"
    )
    captured: dict[str, object] = {}

    hooks_module = types.ModuleType("PyInstaller.utils.hooks")
    hooks_module.collect_submodules = lambda _package: []
    hooks_module.collect_data_files = lambda _package: []
    hooks_module.collect_dynamic_libs = lambda _package: []

    pyinstaller_utils = types.ModuleType("PyInstaller.utils")
    pyinstaller_utils.hooks = hooks_module

    pyinstaller_module = types.ModuleType("PyInstaller")
    pyinstaller_module.utils = pyinstaller_utils

    monkeypatch.setitem(sys.modules, "PyInstaller", pyinstaller_module)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils", pyinstaller_utils)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks_module)

    class AnalysisCapture:
        def __init__(self, *_args, **kwargs) -> None:
            captured.update(kwargs)
            self.pure = []
            self.scripts = []
            self.binaries = kwargs.get("binaries", [])
            self.datas = kwargs.get("datas", [])

    namespace = {
        "__name__": "__pyinstaller_spec_test__",
        "SPECPATH": str(spec_path.parent),
        "Analysis": AnalysisCapture,
        "PYZ": lambda *_args, **_kwargs: object(),
        "EXE": lambda *_args, **_kwargs: object(),
        "COLLECT": lambda *_args, **_kwargs: object(),
    }

    exec(compile(spec_path.read_text(encoding="utf-8"), str(spec_path), "exec"), namespace)
    return captured


def test_windows_spec_includes_runtime_engine_and_self_host_hidden_imports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _execute_windows_spec(monkeypatch)
    hidden_imports = set(captured.get("hiddenimports", []))

    required_imports = {
        "cli.main",
        "cli.host_launcher",
        "cli.bot_loop",
        "config",
        "engine.binding",
        "engine.ocg_backend",
        "protocol.client",
        "protocol.session",
        "_cffi_backend",
    }

    assert required_imports.issubset(hidden_imports)