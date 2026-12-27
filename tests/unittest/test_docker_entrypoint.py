from collections.abc import Sequence
import os
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "docker-entrypoint.sh"
EXPECTED_ARGS = "-c depot_server.config.TORTOISE_ORM migrate"


def _write_exe(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def _run(tmp_path: Path, *, flag: str | None = None, stub_exit: int = 0,
         cmd_args: Sequence[str] = ()) -> tuple[subprocess.CompletedProcess[str], Path, Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "tortoise.log"
    marker = tmp_path / "marker"
    args_file = tmp_path / "args"
    _write_exe(
        bin_dir / "tortoise",
        f'echo "$*" > "{log}"\nexit "${{STUB_EXIT:-0}}"\n',
    )
    _write_exe(
        bin_dir / "cmdstub",
        f': > "{marker}"\n: > "{args_file}"\n'
        f'for a in "$@"; do printf \'%s\\n\' "$a" >> "{args_file}"; done\n',
    )
    env = dict(os.environ)
    env.pop("DEPOT_MIGRATE_ON_START", None)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["STUB_EXIT"] = str(stub_exit)
    if flag is not None:
        env["DEPOT_MIGRATE_ON_START"] = flag
    result = subprocess.run(
        ["sh", str(SCRIPT), "cmdstub", *cmd_args],
        env=env,
        capture_output=True,
        text=True,
    )
    return result, log, marker, args_file


def test_migrates_then_execs_command(tmp_path: Path) -> None:
    result, log, marker, _ = _run(tmp_path)
    assert result.returncode == 0
    assert log.read_text().strip() == EXPECTED_ARGS
    assert marker.exists()


def test_migration_failure_stops_start(tmp_path: Path) -> None:
    result, _, marker, _ = _run(tmp_path, stub_exit=3)
    assert result.returncode == 3
    assert not marker.exists()
    assert "migration" in result.stderr.lower()


def test_flag_false_skips_migration(tmp_path: Path) -> None:
    result, log, marker, _ = _run(tmp_path, flag="false")
    assert result.returncode == 0
    assert not log.exists()
    assert marker.exists()


@pytest.mark.parametrize("value", ["False", "0", ""])
def test_flag_other_values_still_migrate(tmp_path: Path, value: str) -> None:
    result, log, marker, _ = _run(tmp_path, flag=value)
    assert result.returncode == 0
    assert log.read_text().strip() == EXPECTED_ARGS
    assert marker.exists()


def test_exec_passes_arguments_verbatim(tmp_path: Path) -> None:
    result, _, _, args_file = _run(tmp_path, cmd_args=["a b", "c"])
    assert result.returncode == 0
    assert args_file.read_text().splitlines() == ["a b", "c"]
