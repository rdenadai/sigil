"""SEP-123 with SEP-122 "Test dependencies": injected `test` declarations in the native runner."""

import json
from pathlib import Path
import subprocess

import pytest

pytestmark = pytest.mark.e2e


def sigil(linker: tuple[Path, dict[str, str]], root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    binary, environment = linker
    return subprocess.run(
        [binary, *arguments], cwd=root, env=environment, text=True, capture_output=True, timeout=300
    )


def cases(linker: tuple[Path, dict[str, str]], root: Path, source: str, *arguments: str) -> dict[str, dict]:
    (root / "cases_test.sl").write_text(source, encoding="utf-8")
    ran = sigil(linker, root, "test", "cases_test.sl", "--format=json", *arguments)
    assert ran.stdout.startswith("{"), ran.stdout + ran.stderr
    return {result["name"]: result for result in json.loads(ran.stdout)["results"]}


def failures(result: dict) -> list[tuple[bool, str, str, str, str]]:
    return [
        (item["secondary"], item["kind"], item["phase"], item["provider"], item["type"])
        for item in result.get("failures", [])
    ]


GRAPH = """fn base() -> int32:
    print('base')
    return 10

@inject(base)
fn doubled(base: int32) -> int32:
    return base * 2

fn basket() -> Resource[list[int32]]:
    let items: list[int32] = []
    print('open')
    yield items
    print('close')

@inject(base, doubled)
test 'shared dependency'(doubled: int32, base: int32):
    assert doubled == 2 * base

test 'ordinary property'(base: int32):
    assert int64(base) * 2 == int64(base) + int64(base)

@inject(cart=basket)
test 'fresh basket'(cart: list[int32]):
    assert cart.len() == 0

@inject(cart=basket)
test 'a basket for each case'(cart: list[int32], n: int32):
    cart.append(n)
    assert cart.len() == 1
"""


def test_an_injected_test_takes_a_fresh_graph(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    results = cases(standalone_linker, tmp_path, GRAPH, "--cases=3")
    assert {name: result["status"] for name, result in results.items()} == {
        "shared dependency": "pass",
        "ordinary property": "pass",
        "fresh basket": "pass",
        "a basket for each case": "pass",
    }
    # Only injected parameters: one run. The graph builds `base` once.
    assert results["shared dependency"]["stdout"] == "base\n"
    assert "property" not in results["shared dependency"]
    assert results["ordinary property"]["property"]["cases"] == 3
    assert results["fresh basket"]["stdout"] == "open\nclose\n"
    assert results["a basket for each case"]["stdout"] == "open\nclose\n" * 3


ASSERTIONS = """fn basket() -> Resource[list[int32]]:
    let items: list[int32] = []
    print('open')
    yield items
    print('close')

fn counter() -> Resource[int32]:
    print('start')
    yield 1
    print('stop')

fn check(cart: list[int32]) -> None:
    assert cart.len() == 1

@inject(cart=basket, counter)
test 'helper'(cart: list[int32], counter: int32):
    check(cart)
    print('not reached')

fn broken_release() -> Resource[int32]:
    yield 1
    assert false

@inject(cart=basket, broken_release)
test 'release'(cart: list[int32], broken_release: int32):
    assert broken_release == 1

@inject(cart=basket, broken_release)
test 'body and release'(cart: list[int32], broken_release: int32):
    assert broken_release == 2

fn broken_setup() -> Resource[int32]:
    assert false
    yield 1

@inject(cart=basket, broken_setup)
test 'setup'(cart: list[int32], broken_setup: int32):
    print('not reached')

@inject(cart=basket)
test 'shrinks'(cart: list[int32], n: int32):
    assert n < 1000
"""


@pytest.mark.parametrize("arguments", [[], ["--optimize"], ["--sanitize=address"]])
def test_a_failed_assertion_releases_the_scopes(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, arguments: list[str]
) -> None:
    results = cases(standalone_linker, tmp_path, ASSERTIONS, *arguments)
    assert results["helper"]["stdout"] == "open\nstart\nstop\nclose\n"
    assert failures(results["helper"]) == [(False, "assertion", "body", "", "")]
    assert results["release"]["stdout"] == "open\nclose\n"
    assert failures(results["release"]) == [(False, "assertion", "release", "broken_release", "")]
    assert failures(results["body and release"]) == [
        (False, "assertion", "body", "", ""),
        (True, "assertion", "release", "broken_release", ""),
    ]
    assert results["setup"]["stdout"] == "open\nclose\n"
    assert failures(results["setup"]) == [(False, "assertion", "setup", "broken_setup", "")]
    assert results["shrinks"]["property"]["counterexample"] == {"n": "1000"}
    assert all("cleanup" not in result for result in results.values())


FIXTURES = """record Failed:
    text: string

fn yes() -> bool:
    return true

fn basket() -> Resource[list[int32]]:
    let items: list[int32] = []
    print('open')
    yield items
    print('close')

fn broken() -> Resource[int32, Failed]:
    if yes():
        return Err(Failed { text: 'no' })
    yield 1

@inject(cart=basket, broken)
test 'setup'(cart: list[int32], broken: int32):
    print('not reached')

fn refuse() -> Result[None, Failed]:
    return Err(Failed { text: 'no' })

fn sticky() -> Resource[int32, Failed]:
    yield 1
    print('release')
    try refuse()

@inject(sticky)
test 'release'(sticky: int32):
    assert sticky == 1

@inject(cart=basket, sticky)
test 'both'(cart: list[int32], sticky: int32):
    assert sticky == 2

@inject(sticky)
test 'property'(sticky: int32, n: int32):
    assert sticky == 1

@inject(cart=basket)
test 'trap'(cart: list[int32], n: int32):
    if n > 10:
        print(cart.get(int64(n)))
"""


def test_a_failed_provider_fails_the_test_and_stops_its_property(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    results = cases(standalone_linker, tmp_path, FIXTURES, "--seed=7")
    assert results["setup"]["stdout"] == "open\nclose\n"
    assert results["setup"]["stderr"] == "fixture failure: setup of 'broken' at line 13 failed with Failed\n"
    assert failures(results["setup"]) == [(False, "fixture", "setup", "broken", "Failed")]
    assert failures(results["release"]) == [(False, "fixture", "release", "sticky", "Failed")]
    assert results["both"]["stdout"] == "open\nrelease\nclose\n"
    assert failures(results["both"]) == [
        (False, "assertion", "body", "", ""),
        (True, "fixture", "release", "sticky", "Failed"),
    ]
    stopped = results["property"]["property"]
    assert (stopped["cases"], stopped["shrinks"], stopped["saved"]) == (1, 0, False)
    assert results["property"]["stdout"].count("release") == 1
    # A trap ends the process inside the scope: nothing is run again.
    assert results["trap"]["cleanup"] == "incomplete"
    assert results["trap"]["property"]["shrinks"] == 0
    assert results["trap"]["message"].endswith("cleanup did not complete")


ASYNC = """from std.chrono.time import sleep, Duration

record Failed:
    text: string

async fn pause(ms: int64) -> None:
    let _ = await sleep(Duration(ms * 1000000))

async fn connection() -> Resource[list[int32]]:
    let items: list[int32] = []
    print('open')
    yield items
    await pause(2)
    print('close')

async fn verify(items: list[int32]) -> None:
    await pause(2)
    assert items.len() == 1

async fn background() -> None:
    await pause(2)
    assert false

async fn ticker() -> None:
    loop true:
        await pause(1)

@inject(connection)
test 'passes'(connection: list[int32]):
    let running = spawn(ticker())
    await pause(3)
    print('body')

@inject(connection)
test 'awaited helper'(connection: list[int32]):
    await verify(connection)
    print('not reached')

@inject(connection)
test 'background task'(connection: list[int32]):
    let running = spawn(background())
    await pause(200)
    print('not reached')

async fn refuse() -> Result[None, Failed]:
    await pause(1)
    return Err(Failed { text: 'no' })

async fn sticky() -> Resource[int32, Failed]:
    yield 1
    try await refuse()

@inject(connection, sticky)
test 'async release failure'(connection: list[int32], sticky: int32):
    print('body')

@inject(connection)
test 'property'(connection: list[int32], n: int32):
    await pause(0)
    assert n < 500
"""


@pytest.mark.parametrize("arguments", [[], ["--sanitize=address"]])
def test_async_providers_use_the_executor(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, arguments: list[str]
) -> None:
    results = cases(standalone_linker, tmp_path, ASYNC, *arguments)
    assert results["passes"]["stdout"] == "open\nbody\nclose\n", results["passes"]["stderr"]
    for name in ["awaited helper", "background task"]:
        assert results[name]["stdout"] == "open\nclose\n", results[name]["stderr"]
        assert failures(results[name]) == [(False, "assertion", "body", "", "")]
    assert failures(results["async release failure"]) == [(False, "fixture", "release", "sticky", "Failed")]
    assert results["async release failure"]["stdout"] == "open\nbody\nclose\n"
    assert results["property"]["property"]["counterexample"] == {"n": "500"}


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("@inject(one)\ntest 'a'(one: int32 from one):\n    assert true\n", "two sources"),
        ("@inject(one)\ntest 'a'(other: int32):\n    assert true\n", "has no parameter 'one'"),
        ("@inject(missing)\ntest 'a'(missing: int32):\n    assert true\n", "'missing' is not a function"),
        ("@inject(one)\n@inject(one)\ntest 'a'(one: int32):\n    assert true\n", "no other decorator"),
        ("@one\ntest 'a':\n    assert true\n", "A test takes only the attribute @inject"),
        ("@parametrize(one)\n@inject(one)\ntest 'a'(one: int32):\n    assert true\n", "A test takes only the attribute @inject"),
        ("@inject(one)\n@given(one)\ntest 'a'(one: int32):\n    assert true\n", "A test takes only the attribute @inject"),
        ("@one\n@inject(one)\ntest 'a'(one: int32):\n    assert true\n", "A test takes only the attribute @inject"),
        ("@inject(one)\ntest 'a'(one: string):\n    assert true\n", "not the type of 'one'"),
    ],
)
def test_invalid_injected_tests_are_refused(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, source: str, message: str
) -> None:
    (tmp_path / "cases_test.sl").write_text(f"fn one() -> int32:\n    return 1\n\n{source}", encoding="utf-8")
    checked = sigil(standalone_linker, tmp_path, "check", "cases_test.sl")
    assert checked.returncode != 0
    assert message in checked.stdout + checked.stderr


def test_an_injected_test_is_not_part_of_the_program(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = GRAPH + "\nfn main() -> None:\n    print('main')\n"
    (tmp_path / "program.sl").write_text(source, encoding="utf-8")
    ran = sigil(standalone_linker, tmp_path, "program.sl", "--run")
    assert (ran.returncode, ran.stdout) == (0, "main\n"), ran.stderr


OWN_ATTRIBUTE = """fn inject(value: int32) -> int32:
    return value

fn one() -> int32:
    return 1

@inject(one)
test 'compiler attribute'(one: int32):
    assert one == 1

@inject(one)
test 'nothing to release'(one: int32, n: int32):
    let items: list[int32] = []
    if n > 10:
        print(items.get(3))
"""


def test_a_test_knows_only_the_compiler_attribute(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    results = cases(standalone_linker, tmp_path, OWN_ATTRIBUTE)
    assert results["compiler attribute"]["status"] == "pass"
    # A trap with no managed provider leaves no release behind, so the property shrinks.
    assert results["nothing to release"]["property"]["counterexample"] == {"n": "11"}
    assert "cleanup" not in results["nothing to release"]


GENERATOR = """async fn nothing() -> None:
    return

async fn connection() -> Resource[int32]:
    print('open')
    yield 1
    await nothing()
    print('close')

fn numbers() -> Iterator[int32]:
    yield 1
    assert false

fn consume() -> Result[None, Error]:
    for n in numbers():
        print(n)
    return Ok(None)

@inject(connection)
test 'in a generator'(connection: int32):
    let _ = consume()
    await nothing()
"""


@pytest.mark.parametrize("arguments", [[], ["--sanitize=address"]])
def test_an_assertion_in_a_generator_releases_an_async_scope(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, arguments: list[str]
) -> None:
    result = cases(standalone_linker, tmp_path, GENERATOR, *arguments)["in a generator"]
    assert result["stdout"] == "open\n1\nclose\n", result["stderr"]
    assert failures(result) == [(False, "assertion", "body", "", "")]
    assert "cleanup" not in result


PER_TASK = """from std.chrono.time import sleep, Duration

record Failed:
    text: string

async fn pause(ms: int64) -> None:
    let _ = await sleep(Duration(ms * 1000000))

async fn slow() -> Resource[int32]:
    yield 1
    await pause(300)

@inject(slow)
async fn app(slow: int32) -> None:
    return

@inject(slow)
test 'body while another task releases'(slow: int32):
    let running = spawn(app())
    await pause(30)
    assert false

fn yes() -> bool:
    return true

fn broken() -> Resource[int32, Failed]:
    if yes():
        return Err(Failed { text: 'no' })
    yield 1

@inject(broken)
fn handled(broken: int32) -> Result[None, Failed]:
    return Ok(None)

fn outer() -> Resource[int32]:
    let _ = handled()
    assert false
    yield 1

@inject(outer)
test 'setup after a handled failure'(outer: int32):
    print('not reached')

let pending: list[Task[None]] = []

async fn waits() -> Resource[int32]:
    yield 1
    await pending.get(0)
    print('not reached')

@inject(waits)
test 'release needs a task of the test'(waits: int32):
    let running = spawn(pause(100))
    pending.append(running)
    assert false
"""


def test_tasks_keep_their_own_phase(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    results = cases(standalone_linker, tmp_path, PER_TASK)
    body = results["body while another task releases"]
    assert failures(body) == [(False, "assertion", "body", "", "")], body["stderr"]
    setup = results["setup after a handled failure"]
    assert failures(setup) == [(False, "assertion", "setup", "outer", "")], setup["stderr"]
    stuck = results["release needs a task of the test"]
    assert stuck["cleanup"] == "incomplete", stuck["stderr"]
    assert "the release waits for a Task of the test" in stuck["stderr"]
    assert "not reached" not in stuck["stdout"]
