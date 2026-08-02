from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"

_VALID_ARGS = [
    "Host=127.0.0.1",
    "Port=7911",
    "HostInfo=room-pass",
    "Version=40",
    "name=bot",
    "Deck=Random1",
]


def _pythonpath() -> str:
    existing = os.environ.get("PYTHONPATH", "")
    paths = [str(SRC)]
    if existing:
        paths.append(existing)
    return os.pathsep.join(paths)


@pytest.mark.parametrize("expected_exit", [0, 23])
def test_frozen_entrypoint_prepares_packaged_runtime_and_propagates_exit_code(
    tmp_path: Path,
    expected_exit: int,
) -> None:
    executable_dir = tmp_path / "dist"
    runtime_dir = tmp_path / "bundle"
    output_root = tmp_path / "local-app-data"
    executable_dir.mkdir()
    runtime_dir.mkdir()
    output_root.mkdir()

    script = """
import json
import os
import sys
from pathlib import Path
from cli import frozen_main

runtime_dir = Path(os.environ["RUNTIME_DIR"])
executable_dir = Path(os.environ["EXECUTABLE_DIR"])
output_root = Path(os.environ["OUTPUT_ROOT"])
expected_exit = int(os.environ["EXPECTED_EXIT"])
valid_args = os.environ["VALID_ARGS"].split("\\n")

(runtime_dir / "ygopro.exe").write_text("binary", encoding="utf-8")
sys.frozen = True
sys._MEIPASS = str(runtime_dir)
sys.executable = str(executable_dir / "yugiai-player.exe")
os.environ["LOCALAPPDATA"] = str(output_root)

frozen_main._redirect_standard_streams = lambda log_file: None

def fake_run(argv):
    assert list(argv) == valid_args
    print(json.dumps({
        "cwd": str(Path.cwd()),
        "output_dir": os.environ.get("YUGIAI_OUTPUT_DIR"),
        "log_file": os.environ.get("YUGIAI_LOG_FILE"),
        "runtime_dir": os.environ.get("YUGIAI_RUNTIME_DIR"),
        "host_binary": os.environ.get("YUGIAI_EDOPRO_BINARY"),
    }))
    return expected_exit

frozen_main.cli_main.run = fake_run
raise SystemExit(frozen_main.main(valid_args))
""".strip()

    env = {
        **os.environ,
        "PYTHONPATH": _pythonpath(),
        "RUNTIME_DIR": str(runtime_dir),
        "EXECUTABLE_DIR": str(executable_dir),
        "OUTPUT_ROOT": str(output_root),
        "EXPECTED_EXIT": str(expected_exit),
        "VALID_ARGS": "\n".join(_VALID_ARGS),
    }
    for key in (
        "YUGIAI_OUTPUT_DIR",
        "YUGIAI_LOG_FILE",
        "YUGIAI_RUNTIME_DIR",
        "YUGIAI_EDOPRO_BINARY",
    ):
        env.pop(key, None)

    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == expected_exit
    payload = json.loads(result.stdout.strip())
    assert payload["cwd"] == str(executable_dir)
    assert payload["output_dir"] == str(output_root / "yugiai-player")
    assert payload["log_file"] == str(
        output_root / "yugiai-player" / "logs" / "yugiai-player.log"
    )
    assert payload["runtime_dir"] == str(runtime_dir)
    assert payload["host_binary"] == str(runtime_dir / "ygopro.exe")


def test_frozen_entrypoint_propagates_invalid_launch_argument_exit_code() -> None:
    env = {**os.environ, "PYTHONPATH": _pythonpath()}
    result = subprocess.run(
        [sys.executable, "-m", "cli.frozen_main", "NotAKey=1"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 2
    assert "invalid launch argument" in result.stderr


def test_frozen_entrypoint_supports_two_independent_concurrent_launches(
    tmp_path: Path,
) -> None:
    def run_launch(launch_id: str, expected_exit: int) -> tuple[subprocess.CompletedProcess[str], Path, Path, Path]:
        executable_dir = tmp_path / launch_id / "dist"
        runtime_dir = tmp_path / launch_id / "bundle"
        output_root = tmp_path / launch_id / "local-app-data"
        executable_dir.mkdir(parents=True)
        runtime_dir.mkdir(parents=True)
        output_root.mkdir(parents=True)

        script = """
import json
import os
import sys
from pathlib import Path
from cli import frozen_main

runtime_dir = Path(os.environ["RUNTIME_DIR"])
executable_dir = Path(os.environ["EXECUTABLE_DIR"])
output_root = Path(os.environ["OUTPUT_ROOT"])
expected_exit = int(os.environ["EXPECTED_EXIT"])
launch_id = os.environ["LAUNCH_ID"]
valid_args = os.environ["VALID_ARGS"].split("\\n")

(runtime_dir / "ygopro.exe").write_text("binary", encoding="utf-8")
sys.frozen = True
sys._MEIPASS = str(runtime_dir)
sys.executable = str(executable_dir / "yugiai-player.exe")
os.environ["LOCALAPPDATA"] = str(output_root)

frozen_main._redirect_standard_streams = lambda log_file: None

def fake_run(argv):
    assert list(argv) == valid_args
    print(json.dumps({
        "launch_id": launch_id,
        "cwd": str(Path.cwd()),
        "output_dir": os.environ.get("YUGIAI_OUTPUT_DIR"),
        "runtime_dir": os.environ.get("YUGIAI_RUNTIME_DIR"),
        "host_binary": os.environ.get("YUGIAI_EDOPRO_BINARY"),
    }))
    return expected_exit

frozen_main.cli_main.run = fake_run
raise SystemExit(frozen_main.main(valid_args))
""".strip()

        env = {
            **os.environ,
            "PYTHONPATH": _pythonpath(),
            "RUNTIME_DIR": str(runtime_dir),
            "EXECUTABLE_DIR": str(executable_dir),
            "OUTPUT_ROOT": str(output_root),
            "EXPECTED_EXIT": str(expected_exit),
            "VALID_ARGS": "\n".join(_VALID_ARGS),
            "LAUNCH_ID": launch_id,
        }
        for key in (
            "YUGIAI_OUTPUT_DIR",
            "YUGIAI_LOG_FILE",
            "YUGIAI_RUNTIME_DIR",
            "YUGIAI_EDOPRO_BINARY",
        ):
            env.pop(key, None)

        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        return result, executable_dir, runtime_dir, output_root

    with ThreadPoolExecutor(max_workers=2) as executor:
        future_a = executor.submit(run_launch, "launch-a", 11)
        future_b = executor.submit(run_launch, "launch-b", 19)
        result_a, executable_a, runtime_a, output_a = future_a.result()
        result_b, executable_b, runtime_b, output_b = future_b.result()

    assert result_a.returncode == 11
    assert result_b.returncode == 19

    payload_a = json.loads(result_a.stdout.strip())
    payload_b = json.loads(result_b.stdout.strip())

    assert payload_a["launch_id"] == "launch-a"
    assert payload_b["launch_id"] == "launch-b"

    assert payload_a["cwd"] == str(executable_a)
    assert payload_b["cwd"] == str(executable_b)

    assert payload_a["output_dir"] == str(output_a / "yugiai-player")
    assert payload_b["output_dir"] == str(output_b / "yugiai-player")

    assert payload_a["runtime_dir"] == str(runtime_a)
    assert payload_b["runtime_dir"] == str(runtime_b)

    assert payload_a["host_binary"] == str(runtime_a / "ygopro.exe")
    assert payload_b["host_binary"] == str(runtime_b / "ygopro.exe")