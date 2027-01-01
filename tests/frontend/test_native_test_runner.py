"""Exercise the standalone runner for ordinary and property tests."""

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

import pytest

from tests.frontend.native_linker import invoke


@pytest.mark.e2e
def test_standalone_executes_each_test_without_running_main(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "example.sl"
    source.write_text(
        """fn twice(value: int64) -> int64:
    return value * 2

fn main() -> None:
    print('ordinary main')

test 'passes':
    assert twice(21) == 42

test 'fails':
    assert twice(3) == 9

test 'continues after failure':
    assert twice(-3) == -6
""",
        encoding="utf-8",
    )
    directory = tmp_path / "isolated build"
    result = invoke(standalone_linker, source, "test", f"--build-dir={directory}", str(source))
    assert result.returncode == 1
    assert result.stdout.splitlines()[:4] == [
        f"running 3 tests from {source}",
        "test passes ... ok",
        "test fails ... FAILED",
        "test continues after failure ... ok",
    ]
    assert f"\nfailures:\n\n---- fails ({source}) ----\n--- stderr ---\n" in result.stdout
    assert "assertion failed: assert twice(3) == 9" in result.stdout
    assert result.stdout.endswith("killed by signal SIGABRT\n\n2 passed, 1 failed\n")
    assert result.stderr == ""
    assert not list(directory.iterdir())


@pytest.mark.e2e
def test_standalone_runs_scalar_property_tests(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        "test 'property'(value: int32, text: string, flag: bool):\n"
        "    assert value == value and text == text and flag == flag\n",
        encoding="utf-8",
    )
    directory = tmp_path / "isolated build"
    result = invoke(
        standalone_linker,
        source,
        "test",
        "--cases=7",
        "--seed=18446744073709551615",
        f"--build-dir={directory}",
        str(source),
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        f"running 1 test from {source} with seed 18446744073709551615\n"
        "test property ... ok (7 cases)\n\n1 passed, 0 failed\n",
        "",
    )
    assert not list(directory.iterdir())

    invalid = invoke(standalone_linker, source, "test", "--seed=18446744073709551616", str(source))
    assert invalid.returncode == 2
    expected = "argument --seed: expected a whole number from 0 to 18446744073709551615, got '18446744073709551616'"
    assert expected in invalid.stderr


@pytest.mark.e2e
def test_standalone_property_reports_the_seed_and_failing_arguments(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text("test 'property'(value: int32):\n    assert value != value\n")
    result = invoke(
        standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=3", "--max-shrinks=0", str(source)
    )
    assert (result.returncode, result.stderr) == (1, "")
    (outcome,) = json.loads(result.stdout)["results"]
    assert outcome["exit"] == -6
    assert outcome["property"]["seed"] == 42
    assert outcome["property"]["cases"] == 1
    assert outcome["property"]["counterexample"]["value"] == "9892048"


@pytest.mark.e2e
def test_standalone_replays_saved_property_failures_and_forgets_fixed_cases(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text("test 'property'(value: int32):\n    assert value != value\n", encoding="utf-8")
    directory = tmp_path / "artifacts"
    flags = ("test", "--format=json", "--cases=2", "--max-shrinks=0", f"--build-dir={directory}")

    seeded = invoke(standalone_linker, source, *flags, "--seed=42", str(source))
    assert seeded.returncode == 1
    original = json.loads(seeded.stdout)["results"][0]["property"]
    assert original["saved"] is False
    entry = directory / "property.test.failures.json"
    saved = json.loads(entry.read_text())["property"]
    assert saved["seed"] == 42 and saved["case"] == original["cases"]
    other_file = tmp_path / "unrelated.json"
    entry.rename(other_file)
    entry.symlink_to(other_file)
    retry = invoke(standalone_linker, source, *flags, "--seed=43", str(source))
    assert retry.returncode == 1
    assert entry.is_symlink()
    assert json.loads(other_file.read_text()) == {"property": saved}
    entry.unlink()
    other_file.rename(entry)
    # A previous standalone compiler stored one binary file per property.
    key = f"{len(str(source))}:{source}property".encode()
    legacy = directory / f".sigil-property-{hashlib.sha256(key).hexdigest()}.failure"
    legacy.write_bytes(
        f"sigil-property-v1\n42\n{saved['case']}\n".encode()
        + b"".join(word.to_bytes(8, "little") for word in saved["choices"])
    )
    entry.unlink()

    replayed = invoke(standalone_linker, source, *flags, str(source))
    assert replayed.returncode == 1
    persisted = json.loads(replayed.stdout)["results"][0]["property"]
    assert persisted == {**original, "saved": True}
    assert not legacy.exists()
    assert json.loads(entry.read_text()) == {"property": saved}
    other = {"seed": 2**64 - 1, "case": 7, "choices": [0, 2**63, 2**64 - 1]}
    entry.write_text(json.dumps({"property": saved, 'é "2"': other}), encoding="utf-8")

    chosen = invoke(standalone_linker, source, *flags, "--seed=43", str(source))
    assert chosen.returncode == 1
    selected = json.loads(chosen.stdout)["results"][0]["property"]
    assert selected["seed"] == 43
    assert selected["saved"] is False

    source.write_text("test 'property'(value: int32):\n    assert value == value\n", encoding="utf-8")
    fixed = invoke(standalone_linker, source, *flags, str(source))
    assert fixed.returncode == 0
    assert json.loads(fixed.stdout)["results"][0]["property"]["cases"] == 2
    assert json.loads(entry.read_text()) == {'é "2"': other}


@pytest.mark.e2e
def test_standalone_generates_compound_property_arguments(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """test 'compound'(nested: list[map[string, set[int32]]],
                fixed: array[tuple[int32, string], 3], variadic: tuple[bool, ...],
                optional: Option[Result[None, string]], choice: Union[int8, int32, float32, string]):
    assert nested == nested
    assert len(fixed) == 3
    assert len(variadic) >= 1
    assert optional == optional
    if choice is float32:
        assert choice == choice or choice != choice
    else:
        assert choice == choice
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--cases=20", "--seed=42", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        f"running 1 test from {source} with seed 42\ntest compound ... ok (20 cases)\n\n1 passed, 0 failed\n",
        "",
    )


@pytest.mark.e2e
def test_standalone_property_runs_draw_and_explicit_record_generator(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """record Point:
    x: int32
    name: string

fn point(value: int32) -> Point:
    return Point { x: value, name: 'point' }

test 'explicit'(point_value: Point from point(7), chosen: int32 from perform Draw.int32(3, 8),
                coin: bool from perform Draw.bool(), fixed: int64 from 9):
    assert point_value.x == 7 and point_value.name == 'point'
    assert chosen >= 3 and chosen <= 8
    assert coin == coin
    assert fixed == 9

test 'reports'(value: Point from point(7)):
    assert value.x == 0
""",
        encoding="utf-8",
    )
    outcome = invoke(
        standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=12", "--max-shrinks=0", str(source)
    )
    assert (outcome.returncode, outcome.stderr) == (1, "")
    passed, failed = json.loads(outcome.stdout)["results"]
    assert passed["status"] == "pass"
    assert failed["property"]["counterexample"] == {"value": "Point { x: 7, name: 'point' }"}


@pytest.mark.e2e
def test_standalone_property_uses_standard_draw_combinators(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """from std.language.testing import Draw, list_of

fn small() -> int32 & {Draw}:
    return perform Draw.int32(1, 9)

test 'draws list'(numbers: list[int32] from list_of(small)):
    for value in numbers:
        assert 1 <= value and value <= 9
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--cases=25", "--seed=42", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        f"running 1 test from {source} with seed 42\ntest draws list ... ok (25 cases)\n\n1 passed, 0 failed\n",
        "",
    )


@pytest.mark.e2e
def test_standalone_rejects_effects_other_than_draw_in_generators(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "effectful.sl"
    source.write_text(
        """fn impure() -> string:
    return input()

test 'effectful'(value: string from impure()):
    assert value != ''
""",
        encoding="utf-8",
    )
    checked = invoke(standalone_linker, source, "check", "--format=json", str(source))
    assert (checked.returncode, checked.stderr) == (0, "")
    (diagnostic,) = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == "E0375"
    assert diagnostic["message"] == "A generator can perform only Draw, so that a case depends on its choices alone"


@pytest.mark.e2e
def test_standalone_reports_comparison_operands_and_match_pattern(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "assertions.sl"
    source.write_text(
        """fn observe(value: string) -> string:
    print(value)
    return value

test 'passes':
    assert [1, 2] == [1, 2]
    assert None == None
    assert (7, 'same') matches (7, same)

test 'comparison':
    assert observe('actual') == observe('expected')

test 'pattern':
    assert (7, 'actual') matches (8, _)
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--format=json", str(source))
    assert (result.returncode, result.stderr) == (1, "")
    passed, comparison, pattern = json.loads(result.stdout)["results"]
    assert passed["status"] == "pass"
    assert comparison["stdout"] == "actual\nexpected\n"
    assert "assertion failed: assert observe('actual') == observe('expected')\n" in comparison["stderr"]
    assert "  left:  actual\n  right: expected\n  first difference at index 0: " in comparison["stderr"]
    assert pattern["stderr"].endswith("  value:   (7, actual)\n  pattern: (8, _)\n")


@pytest.mark.e2e
def test_standalone_discovers_and_filters_tests_in_directory(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    project = tmp_path / "suite"
    project.mkdir()
    (project / "nested").mkdir()
    (project / ".hidden").mkdir()
    (project / "a.sl").write_text("test 'keep first':\n    assert true\ntest 'skip':\n    assert false\n")
    (project / "nested" / "b_test.sl").write_text("test 'keep nested':\n    assert true\n")
    (project / ".hidden" / "hidden_test.sl").write_text("test 'keep hidden':\n    assert false\n")
    (project / "link_test.sl").symlink_to(project / ".hidden" / "hidden_test.sl")
    (project / "other.sl").write_text("fn main(:\n")

    build = tmp_path / "artifacts"
    result = invoke(standalone_linker, project / "a.sl", "test", str(project), "--filter=keep", f"--build-dir={build}")
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout.splitlines() == [
        f"running 1 test from {project / 'a.sl'}",
        "test keep first ... ok",
        f"running 1 test from {project / 'nested' / 'b_test.sl'}",
        "test keep nested ... ok",
        "",
        "2 passed, 0 failed",
    ]
    assert not list(build.iterdir())


@pytest.mark.e2e
def test_standalone_test_fail_fast_removes_unrun_artifacts(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "test.sl"
    source.write_text("test 'fail':\n    assert false\ntest 'unrun':\n    print('unexpected')\n")
    build = tmp_path / "artifacts"
    result = invoke(standalone_linker, source, "test", "--fail-fast", str(source), f"--build-dir={build}")
    assert result.returncode == 1
    assert result.stdout.startswith(f"running 2 tests from {source}\ntest fail ... FAILED\n")
    assert "test unrun" not in result.stdout
    assert "assertion failed" in result.stdout
    assert result.stdout.endswith("killed by signal SIGABRT\n\n0 passed, 1 failed\n")
    assert result.stderr == ""
    assert not list(build.iterdir())


@pytest.mark.e2e
def test_standalone_reports_captured_tests_as_json(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "report.sl"
    source.write_text(
        "test 'pass':\n    print('the answer: π')\ntest 'trap':\n    print('about to fail')\n    assert false\n"
    )
    result = invoke(standalone_linker, source, "test", "--format=json", str(source))
    assert (result.returncode, result.stderr) == (1, "")
    document = json.loads(result.stdout)
    assert document["schema"] == "sigilc.tests/1"
    assert document["diagnostics"] == []
    passed, failed = document["results"]
    assert passed == {
        "file": f"{tmp_path.name}/report.sl",
        "name": "pass",
        "status": "pass",
        "exit": 0,
        "stdout": "the answer: π\n",
        "stderr": "",
        "message": None,
    }
    assert failed["status"] == "fail" and failed["exit"] == -6
    assert failed["stdout"] == "about to fail\n"
    assert "assertion failed" in failed["stderr"]
    assert failed["message"] == "killed by signal SIGABRT"
    rejected = invoke(standalone_linker, source, "test", "--format=json", "--no-capture", str(source))
    assert rejected.returncode == 1
    assert rejected.stdout == ""
    assert rejected.stderr == "Error: --no-capture cannot be combined with --format=json\n"


@pytest.mark.e2e
def test_standalone_reports_test_compile_errors_as_json(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "report.sl"
    source.write_text("test 'broken':\n    let value: string = 5\n")
    result = invoke(standalone_linker, source, "test", "--format=json", str(source))
    assert (result.returncode, result.stderr) == (1, "")
    document = json.loads(result.stdout)
    assert document["schema"] == "sigilc.tests/1"
    assert document["results"] == []
    assert document["diagnostics"][0]["stage"] == "analyzer"


@pytest.mark.e2e
def test_standalone_shows_passing_output_only_when_requested(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "report.sl"
    source.write_text("test 'pass':\n    print('child output')\n")
    captured = invoke(standalone_linker, source, "test", str(source))
    streamed = invoke(standalone_linker, source, "test", "--no-capture", str(source))
    assert (captured.returncode, captured.stdout, captured.stderr) == (
        0,
        f"running 1 test from {source}\ntest pass ... ok\n\n1 passed, 0 failed\n",
        "",
    )
    assert (streamed.returncode, streamed.stdout, streamed.stderr) == (
        0,
        f"running 1 test from {source}\nchild output\ntest pass ... ok\n\n1 passed, 0 failed\n",
        "",
    )


@pytest.mark.e2e
def test_standalone_links_each_test_file_once_and_runs_async_tests(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    _, environment = standalone_linker
    linker = Path(environment["PATH"]) / "cc"
    cc = linker.resolve()
    linker.unlink()
    invocations = tmp_path / "linked.log"
    linker.write_text(
        f"#!/bin/sh\nprintf 'linked\\n' >> {shlex.quote(str(invocations))}\nexec {shlex.quote(str(cc))} \"$@\"\n"
    )
    linker.chmod(0o755)
    source = tmp_path / "suite.sl"
    source.write_text(
        """import std.chrono.time as time

let counter: int32 = 0

test 'sync':
    assert counter == 0
    counter += 1

test 'async':
    await time.sleep(time.milliseconds(1))
    assert counter == 0
"""
    )
    result = invoke(standalone_linker, source, "test", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        f"running 2 tests from {source}\ntest sync ... ok\ntest async ... ok\n\n2 passed, 0 failed\n",
        "",
    )
    assert invocations.read_text() == "linked\n"


@pytest.mark.e2e
def test_standalone_shrinks_a_property_without_changing_the_failed_assertion(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text("test 'property'(value: int32):\n    assert value >= 0\n    assert value < 3\n")
    result = invoke(
        standalone_linker,
        source,
        "test",
        "--format=json",
        "--seed=42",
        "--cases=1",
        "--max-shrinks=100",
        str(source),
    )
    assert (result.returncode, result.stderr) == (1, "")
    (outcome,) = json.loads(result.stdout)["results"]
    report = outcome["property"]
    assert report["counterexample"] == {"value": "3"}
    assert report["shrinks"] > 0
    assert "assert value < 3" in outcome["stderr"]


@pytest.mark.e2e
def test_standalone_property_keeps_only_the_tail_of_noisy_output(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        "test 'noisy'(value: int32):\n"
        "    for index in 0..32:\n"
        "        print('xyz'.repeat(2048))\n"
        "    print('finished')\n"
    )
    result = invoke(standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=1", str(source))
    assert (result.returncode, result.stderr) == (0, "")
    (outcome,) = json.loads(result.stdout)["results"]
    assert len(outcome["stdout"]) == 65536
    assert outcome["stdout"].endswith("finished\n")


@pytest.mark.e2e
def test_standalone_generates_bounded_refinements_in_nested_property_types(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "limits.sl").write_text(
        """module limits

export type Port = int32 where 65000 <= value <= 65535
export type Service = Port where value >= 65490 and value % 2 == 0
export type Name = string where 3 <= len(value) <= 4
"""
    )
    source = tmp_path / "property.sl"
    source.write_text(
        """from limits import Service, Name

test 'checked generators'(ports: list[Service], name: Name, flag: Confirmed):
    assert len(name) >= 3 and len(name) <= 4
    assert flag
    for port in ports:
        assert port >= 65490 and port <= 65535
        assert port % 2 == 0

type Confirmed = bool where value
"""
    )
    result = invoke(standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=30", str(source))
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    (outcome,) = json.loads(result.stdout)["results"]
    assert outcome["property"]["cases"] == 30


@pytest.mark.e2e
def test_standalone_reports_refinement_with_no_values(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """type Impossible = int32 where value > 30 and value < 2

test 'impossible'(value: Impossible):
    assert false
"""
    )
    result = invoke(standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=3", str(source))
    assert (result.returncode, result.stderr) == (1, ""), result.stdout
    (outcome,) = json.loads(result.stdout)["results"]
    assert "Impossible" in outcome["stderr"]
    assert "value > 30 and value < 2" in outcome["stderr"]
    assert "assert false" not in outcome["stderr"]


@pytest.mark.e2e
def test_standalone_round_trips_generated_refinements_through_json_records(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """import std.formats.json as json
from std.formats.json import FromJson, JsonError, ToJson

type Port = int32 where value in 65000..65536

@derive(FromJson, ToJson)
record Endpoint:
    port: int32

fn round_trip(port: Port) -> Result[int32, JsonError]:
    let text = try json.dump(Endpoint { port: port })
    let decoded = try json.parse_as[Endpoint](text)
    return Ok(decoded.port)

test 'JSON preserves a checked port'(port: Port):
    let preserved = match round_trip(port):
        Ok(decoded) => decoded == port
        Err(_) => false
    assert preserved
"""
    )
    result = invoke(standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=15", str(source))
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    (outcome,) = json.loads(result.stdout)["results"]
    assert outcome["property"]["cases"] == 15


@pytest.mark.e2e
def test_standalone_samples_exact_and_bounded_real_refinements(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """type Exact = float64 where value == 0.3125
type Interval = float32 where 0.125 <= value <= 0.375

test 'sample real refinements'(point: Exact, width: Interval):
    assert point == 0.3125
    assert width >= 0.125 and width <= 0.375
"""
    )
    result = invoke(standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=15", str(source))
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    (outcome,) = json.loads(result.stdout)["results"]
    assert outcome["property"]["cases"] == 15


@pytest.mark.e2e
def test_standalone_shrinks_and_renders_a_refined_counterexample(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """type Port = int32 where 10 <= value <= 16

test 'minimal broken port'(port: Port):
    assert port < 13
"""
    )
    result = invoke(standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=30", str(source))
    assert (result.returncode, result.stderr) == (1, ""), result.stdout
    (outcome,) = json.loads(result.stdout)["results"]
    assert outcome["property"]["counterexample"] == {"port": "13"}


@pytest.mark.e2e
def test_standalone_property_executes_a_solver_candidate_before_random_cases(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """test 'edge'(value: int32):
    assert value != 7654321

test 'recheck'(value: int32):
    assert value != 7654322
""",
        encoding="utf-8",
    )
    solver = tmp_path / "z3"
    solver.write_text(
        """#!/bin/sh
if [ "$1" = '--version' ]; then
    printf 'Z3 version 4.13.3\n'
else
    /bin/cat >/dev/null
    printf 'sat\n((v1 7654321))\n'
fi
""",
        encoding="utf-8",
    )
    solver.chmod(0o755)
    executable, environment = standalone_linker
    compiler = executable, environment | {"PATH": f"{tmp_path}:{environment['PATH']}"}
    checked = invoke(
        compiler, source, "test", "--verify", "--format=json", "--seed=42", "--cases=3", "--max-shrinks=0", str(source)
    )
    assert (checked.returncode, checked.stderr) == (1, "")
    report = json.loads(checked.stdout)
    assert report["diagnostics"] == []
    edge, recheck = report["results"]
    assert (edge["status"], edge["property"]["solved"]) == ("fail", True)
    assert edge["property"]["counterexample"] == {"value": "7654321"}
    assert (recheck["status"], recheck["property"]["solved"], recheck["property"]["cases"]) == ("pass", False, 3)


@pytest.mark.e2e
def test_retained_test_binary_uses_source_indices_after_filtering(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "sample.sl"
    source.write_text("test 'unselected':\n    assert false\n\ntest 'chosen':\n    assert true\n", encoding="utf-8")
    directory = tmp_path / "artifacts"
    flags = ("test", "--keep-intermediates", f"--build-dir={directory}")
    result = invoke(standalone_linker, source, *flags, "--filter=chosen", str(source))
    assert result.returncode == 0, result.stderr
    assert "test chosen ... ok" in result.stdout
    assert "unselected" not in result.stdout
    assert {item.name for item in directory.iterdir()} == {"sample.test", "sample.test.ll", "sample.test.o"}
    (directory / "sample.test").unlink()
    empty = invoke(standalone_linker, source, *flags, "--filter=unknown", str(source))
    assert empty.returncode == 0, empty.stderr
    assert (directory / "sample.test").is_file()


@pytest.mark.e2e
def test_async_properties_wait_for_each_case_and_propagate_failures(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "asyncprop.sl"
    source.write_text(
        """import std.chrono.time as time

async fn echo(items: list[int32]) -> list[int32]:
    await time.sleep(time.milliseconds(0))
    return items

test 'works'(items: list[int32]):
    let copied = await echo(items)
    assert copied == items

test 'cancelled'(items: list[int32]):
    let task = echo(items)
    cancel(task)
    let copied = await task
    assert copied != items

test 'failing'(items: list[int32]):
    let copied = await echo(items)
    assert copied != items
""",
        encoding="utf-8",
    )
    result = invoke(
        standalone_linker, source, "test", "--format=json", "--cases=2", "--seed=4", "--max-shrinks=0", str(source)
    )
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert not report["diagnostics"]
    passed, cancelled, failed = report["results"]
    assert (passed["status"], passed["property"]["cases"]) == ("pass", 2)
    assert (cancelled["status"], cancelled["exit"], cancelled["stderr"]) == ("fail", 1, "cancelled\n")
    assert (failed["status"], failed["exit"]) == ("fail", -6)
    assert "assertion failed: assert copied != items" in failed["stderr"]


@pytest.mark.e2e
def test_property_parameter_does_not_wrap_a_computed_generator_result(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "invalid.sl"
    source.write_text(
        """fn value() -> int32:
    return 1

test 'wrong'(a: Option[int32] from value()):
    assert true
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--format=json", str(source))
    assert result.returncode == 1
    diagnostic = json.loads(result.stdout)["diagnostics"][0]
    assert diagnostic["code"] == "E0300"
    assert diagnostic["message"] == "The generator gives int32, not Option[int32]"


@pytest.mark.e2e
def test_standalone_json_matches_the_reference_bytes(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "r\u00e9_test.sl"
    source.write_text(
        "test 'ol\u00e1 \U0001f600 \"q\"':\n    print('\u00e7\\t\u2028\\\\')\ntest 'fails':\n    assert 1 == 2\n",
        encoding="utf-8",
    )
    broken = tmp_path / "broken.sl"
    broken.write_text("fn main():\n    let caf\u00e9: int64 = 'ol\u00e1'\n", encoding="utf-8")
    compiler, environment = standalone_linker
    root = Path(__file__).parents[2]
    for args in (["test", "--format=json", source.name], ["check", "--format=json", broken.name]):
        expected = subprocess.run(
            [sys.executable, "-m", "src.cli", *args],
            cwd=tmp_path,
            env={name: value for name, value in os.environ.items() if not name.startswith("SIGIL_")}
            | {"PYTHONPATH": str(root)},
            capture_output=True,
            timeout=120,
            check=False,
        )
        actual = subprocess.run(
            [compiler, *args], cwd=tmp_path, env=environment, capture_output=True, timeout=120, check=False
        )
        assert (actual.returncode, actual.stdout) == (expected.returncode, expected.stdout)
