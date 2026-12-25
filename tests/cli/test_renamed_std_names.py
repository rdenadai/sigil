"""The help for a program that still uses the names of std from before the reasons.

Coverage: docs/examples/02-intermediate/22-files.sl and docs/examples/04-expert/21c-async-files.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.cli.std_modules import analyze

FAILED = "from std.{module} import {name}\n\nfn show(error: {name}) -> None:\n    {use}\n\nfn main() -> None:\n    print(1)\n"


def helps(tmp_path: Path, source: str) -> list[tuple[str, str]]:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    return [(str(error), error.help) for error in caught.value.exceptions]


@pytest.mark.parametrize(
    ("module", "name", "use", "help"),
    [
        ("files.io", "IoError", "print(error.code == 'not_found')", "Compare 'reason' with IoReason.NotFound"),
        ("network.net", "NetError", "print('dns_failed' != error.code)", "Compare 'reason' with NetReason.DnsFailed"),
        ("numbers.matrix", "MatrixError", "print(error.code == 'ragged')", "Compare 'reason' with MatrixReason.Ragged"),
        (
            "concurrent.worker",
            "WorkerError",
            "print(error.code == 'worker_failure')",
            "with `Other { errno }` of WorkerReason",
        ),
        ("system.shared", "SharedError", "print(error.code == 'no_such')", "such as SharedReason.InvalidArgument"),
        (
            "numbers.random",
            "RandomError",
            "print(error.code == 'unavailable')",
            "Compare 'reason' with RandomReason.Unavailable",
        ),
        (
            "numbers.random",
            "RandomError",
            "print(error.code == 'random_failure')",
            "such as RandomReason.InvalidArgument",
        ),
        ("system.process", "ProcessError", "print(error.code)", "Use 'reason', a value of the enum ProcessReason"),
        (
            "files.io",
            "IoError",
            "print(IoError { code: 'x', message: 'm' })",
            "Use 'reason', a value of the enum IoReason",
        ),
        (
            "files.io",
            "IoError",
            "match error:\n        IoError { code } => print(code)",
            "Use 'reason', a value of the enum IoReason",
        ),
    ],
)
def test_the_old_code_of_an_error(tmp_path: Path, module: str, name: str, use: str, help: str) -> None:
    [(message, found)] = helps(tmp_path, FAILED.format(module=module, name=name, use=use))[:1]
    assert "code" in message and help in found


def test_the_code_of_another_error_inside_a_field(tmp_path: Path) -> None:
    source = (
        "from std.files.io import IoError\n\nclass Load:\n    pub error: IoError\n    pub fn new(error: IoError):\n"
        "        self.error = error\n\nfn show(load: Load) -> bool:\n    return load.error.code == 'no_space'\n\n"
        "fn main() -> None:\n    print(1)\n"
    )
    [(_, found)] = helps(tmp_path, source)
    assert found == "Compare 'reason' with IoReason.NoSpace instead, and import IoReason"


def test_a_record_of_the_program_keeps_the_usual_help(tmp_path: Path) -> None:
    source = (
        "record IoError:\n    message: string\n\nfn show(error: IoError) -> bool:\n"
        "    return error.code == 'not_found'\n\nfn main() -> None:\n    print(1)\n"
    )
    [(_, found)] = helps(tmp_path, source)
    assert found == "Use one of the record's declared fields"


@pytest.mark.parametrize(("old", "new"), [("read_file", "read_bytes"), ("write_file", "write_bytes")])
def test_the_old_name_of_a_function(tmp_path: Path, old: str, new: str) -> None:
    expected = f"Use io.{new}, the new name of {old}"
    main = "fn main() -> None:\n    print(1)\n"
    assert helps(tmp_path, f"from std.files.io import {old}\n\n{main}")[0][1] == expected
    assert (
        helps(
            tmp_path, f"import std.files.io as files\n\nasync fn use() -> None:\n    await files.{old}('a')\n\n{main}"
        )[0][1]
        == expected
    )


@pytest.mark.parametrize("name", ["unknown", "read_files"])
def test_an_unknown_function_has_no_help(tmp_path: Path, name: str) -> None:
    [(message, found)] = helps(tmp_path, f"import std.files.io as io\n\nfn main() -> None:\n    io.{name}('a')\n")
    assert "Unknown member" in message and not found
