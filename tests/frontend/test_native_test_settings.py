"""The `[test]` settings of `sigil.toml` and their profiles (SEP-122)."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.native_linker import invoke

MANIFEST = """[package]
name = "shop"

[test]
config = "tests/settings.toml"

[test.profile.dev.property]
cases = 20

[test.profile.ci.property]
cases = 1000
"""

EXTERNAL = """[property]
cases = 7

[profile.ci.property]
cases = 5000
max_shrinks = 3
"""

PROPERTY = "test 'number'(n: int32):\n    assert int64(n) - int64(n) == 0\n"


def project(tmp_path: Path, manifest: str = MANIFEST, program: str = PROPERTY) -> Path:
    folder = tmp_path / "shop"
    (folder / "tests").mkdir(parents=True, exist_ok=True)
    (folder / "sigil.toml").write_text(manifest, encoding="utf-8")
    (folder / "tests" / "settings.toml").write_text(EXTERNAL, encoding="utf-8")
    (folder / "tests" / "number_test.sl").write_text(program, encoding="utf-8")
    return folder / "tests" / "number_test.sl"


def run(toolchain: tuple[Path, dict[str, str]], source: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return invoke(toolchain, source, "test", *arguments, str(source))


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("arguments", "cases"),
    [((), 7), (("--profile", "dev"), 20), (("--profile=ci",), 1000), (("--profile=ci", "--cases=50"), 50)],
    ids=["base", "dev", "ci", "command line"],
)
def test_the_layers_of_the_settings(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, arguments: tuple[str, ...], cases: int
) -> None:
    result = run(standalone_linker, project(tmp_path), *arguments)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"test number ... ok ({cases} cases)" in result.stdout


@pytest.mark.e2e
def test_seed_replay_fail_fast_and_profile_in_the_report(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    manifest = (
        MANIFEST
        + '\n[test.profile.fixed]\nfail_fast = true\n\n[test.profile.fixed.property]\nseed = "18446744073709551615"\n'
    )
    source = project(tmp_path, manifest, "test 'a':\n    assert false\n\ntest 'b':\n    assert true\n")
    stopped = run(standalone_linker, source, "--profile=fixed")
    assert "0 passed, 1 failed" in stopped.stdout, stopped.stdout + stopped.stderr

    source = project(tmp_path, manifest, "test 'number'(n: int32):\n    assert n != n\n")
    seeded = run(standalone_linker, source, "--profile=fixed", "--max-shrinks=0")
    assert "with seed 18446744073709551615" in seeded.stdout
    assert "--profile=fixed" in seeded.stdout
    fresh = run(standalone_linker, source, "--profile=fixed", "--random-seed", "--no-replay", "--format=json")
    assert json.loads(fresh.stdout)["results"][0]["property"]["seed"] != 18446744073709551615
    replayed = run(standalone_linker, source, "--replay", "--format=json")
    assert json.loads(replayed.stdout)["results"][0]["property"]["saved"] is True
    ignored = run(standalone_linker, source, "--no-replay", "--format=json")
    assert json.loads(ignored.stdout)["results"][0]["property"]["saved"] is False


@pytest.mark.e2e
def test_timeout_and_capture_of_the_settings(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    manifest = '[package]\nname = "shop"\n\n[test]\ntimeout = 500\ncapture = false\n'
    program = (
        "import std.chrono.time as time\n\ntest 'slow':\n    print('seen')\n    await time.sleep(time.seconds(20.0))\n"
    )
    source = project(tmp_path, manifest, program)
    result = run(standalone_linker, source)
    assert result.returncode == 1, result.stderr
    assert "timed out after 500ms" in result.stdout
    # JSON keeps capture, whatever the file says.
    captured = run(standalone_linker, source, "--format=json")
    assert json.loads(captured.stdout)["results"][0]["status"] == "fail"
    parallel = run(standalone_linker, source, "--jobs=2")
    assert "--no-capture cannot be combined with --jobs" in parallel.stderr


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("table", "arguments", "message"),
    [
        ("[test]\ncolour = true\n", (), "unknown key 'colour'"),
        ("[test]\ntimeout = 0\n", (), "'timeout' must be a whole number"),
        ("[test.property]\ncases = 0\n", (), "'cases' must be a whole number"),
        ("[test.coverage]\nlines = 1\n", (), "unknown key 'lines'"),
        ("[test.profile.ci.coverage]\nfail_under = 101\n", (), "fail_under"),
        ("[test.profile.ci]\nconfig = 'x.toml'\n", (), "unknown key 'config'"),
        ("[test]\nconfig = '../x.toml'\n", (), "must be a file of the project"),
        ("[test]\nfail_fast = false\n", ("--profile=nope",), "unknown test profile 'nope'"),
        ("[test]\n", ("--seed=1", "--replay"), "--seed cannot be combined with --replay"),
        ("[test]\n", ("--replay", "--no-replay"), "--replay cannot be combined with --no-replay"),
    ],
)
def test_bad_settings_stop_before_discovery(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, table: str, arguments: tuple, message: str
) -> None:
    source = project(tmp_path, f'[package]\nname = "shop"\n\n{table}')
    result = run(standalone_linker, source, *arguments)
    assert result.returncode != 0
    assert message in result.stdout + result.stderr
    assert "running" not in result.stdout
