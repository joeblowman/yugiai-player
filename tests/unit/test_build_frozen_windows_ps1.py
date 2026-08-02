from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


def _powershell_executable() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


def _run_validate_dist(script_path: Path, dist_path: Path) -> subprocess.CompletedProcess[str]:
    pwsh = _powershell_executable()
    if pwsh is None:
        pytest.skip("PowerShell is required for build-frozen-windows.ps1 validation tests.")

    return subprocess.run(
        [
            pwsh,
            "-NoProfile",
            "-File",
            str(script_path),
            "-ValidateDistOnly",
            "-DistPath",
            str(dist_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_validate_dist_only_rejects_bundle_without_support_files(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / "build-frozen-windows.ps1"

    bundle_path = tmp_path / "dist" / "yugiai-player"
    bundle_path.mkdir(parents=True)
    (bundle_path / "yugiai-player.exe").write_bytes(b"MZ")

    result = _run_validate_dist(script_path=script_path, dist_path=tmp_path / "dist")

    assert result.returncode != 0
    assert "missing PyInstaller support artifacts" in result.stderr


def test_validate_dist_only_accepts_nonempty_onefolder_layout(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / "build-frozen-windows.ps1"

    bundle_path = tmp_path / "dist" / "yugiai-player"
    support_dir = bundle_path / "_internal"
    support_dir.mkdir(parents=True)
    (bundle_path / "yugiai-player.exe").write_bytes(b"MZ")
    (support_dir / "python311.dll").write_bytes(b"binary")

    result = _run_validate_dist(script_path=script_path, dist_path=tmp_path / "dist")

    assert result.returncode == 0
    assert "Frozen one-folder bundle validation succeeded" in result.stdout
