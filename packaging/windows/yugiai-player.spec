# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules


SPEC_ROOT = Path(SPECPATH).resolve()
PROJECT_ROOT = SPEC_ROOT.parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
ENTRYPOINT = SRC_ROOT / "cli" / "frozen_main.py"


def _safe_collect_submodules(package: str) -> list[str]:
    try:
        return collect_submodules(package)
    except Exception:
        return []


def _safe_collect_data_files(package: str) -> list[tuple[str, str]]:
    try:
        return collect_data_files(package)
    except Exception:
        return []


def _safe_collect_dynamic_libs(package: str) -> list[tuple[str, str]]:
    try:
        return collect_dynamic_libs(package)
    except Exception:
        return []


def _runtime_binary_candidates() -> list[tuple[str, str]]:
    runtime_roots = (
        PROJECT_ROOT / "ProjectIgnis",
        PROJECT_ROOT / "edopro-yugiai" / "build",
        PROJECT_ROOT / "edopro-yugiai" / "bin",
    )
    runtime_files = (
        "ocgcore.dll",
        "ygopro.exe",
    )

    binaries: list[tuple[str, str]] = []
    for root in runtime_roots:
        for filename in runtime_files:
            candidate = root / filename
            if candidate.is_file():
                binaries.append((str(candidate), "."))
    return binaries


explicit_hidden_imports = {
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

for package in ("numpy", "numba", "llvmlite", "cffi"):
    explicit_hidden_imports.update(_safe_collect_submodules(package))

explicit_datas: list[tuple[str, str]] = []
for package in ("numpy", "numba", "llvmlite", "cffi"):
    explicit_datas.extend(_safe_collect_data_files(package))

explicit_binaries: list[tuple[str, str]] = []
for package in ("numpy", "numba", "llvmlite", "cffi"):
    explicit_binaries.extend(_safe_collect_dynamic_libs(package))
explicit_binaries.extend(_runtime_binary_candidates())

# Deterministic de-duplication to keep the spec stable across runs.
explicit_binaries = list(dict.fromkeys(explicit_binaries))
explicit_datas = list(dict.fromkeys(explicit_datas))


a = Analysis(
    [str(ENTRYPOINT)],
    pathex=[str(SRC_ROOT)],
    binaries=explicit_binaries,
    datas=explicit_datas,
    hiddenimports=sorted(explicit_hidden_imports),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="yugiai-player",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="yugiai-player",
)