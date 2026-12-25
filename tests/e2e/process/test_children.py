"""Starting, waiting for, and signalling `std.system.process` children, natively and under AddressSanitizer.

Coverage program: docs/examples/04-expert/21d-child-processes.sl.
"""

import os
import signal
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary, run_program, run_with_asan
from tests.e2e.process.programs import PRELUDE, program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_exit_codes_and_signals_end_up_in_the_status(tmp_path: Path) -> None:
    source = program(
        "let failed = try await process.run('sh', ['-c', 'exit 7'])",
        "print(`{shown(failed.status)} {process.success(failed.status)}`)",
        "let killed = try await process.run('sh', ['-c', 'kill -TERM $$'])",
        "print(`{shown(killed.status)} {process.success(killed.status)}`)",
        "let fine = try await process.run('true')",
        "print(`{shown(fine.status)} {process.success(fine.status)}`)",
    )
    run_with_asan(tmp_path, source, "exit 7 false\nsignal 15 false\nexit 0 true\n")


def test_kill_signals_a_running_child_and_waits_share_its_status(tmp_path: Path) -> None:
    source = program(
        "let child = try await process.start('sleep', ['30'])",
        "print(process.pid(child) > 0 and process.pid(child) != process.id())",
        "print(`{word(process.kill(child, 0))} {word(process.kill(child, 65))}`)",
        "print(word(process.kill(child, process.SIGTERM)))",
        "let first = spawn(process.wait(child))",
        "let second = spawn(process.wait(child))",
        "print(`{shown(try await first)} {shown(try await second)} {shown(try await process.wait(child))}`)",
        # A reaped pid may belong to another process by now: the signal is not sent.
        "print(word(process.kill(child, process.SIGKILL)))",
        "print(process.pid(child) > 0)",
    )
    run_with_asan(
        tmp_path, source, "true\nInvalidArgument InvalidArgument\nok\nsignal 15 signal 15 signal 15\nok\ntrue\n"
    )


def test_a_child_that_cannot_start_is_an_error_of_the_start(tmp_path: Path) -> None:
    source = program(
        "print(word(await process.run('no-such-program-sigil')))",
        "print(word(await process.run('/no/such/folder/program')))",
        "print(word(await process.run('/etc/passwd')))",
        "print(word(await process.run('true', env={'PATH': '/no/such/folder'})))",
        "print(word(await process.run('true', cwd='/no/such/folder')))",
        "print(word(await process.run('')))",
        "print(word(await process.run('echo', ['a\\u{0}b'])))",
        "print(word(await process.run('true', cwd='')))",
        "print(word(await process.run('true', env={'A=B': 'c'})))",
        "print(word(await process.run('true', env={'': 'c'})))",
        "print(word(await process.run('true', env={'A': 'c\\u{0}'})))",
    )
    expected = "NotFound\nNotFound\nPermissionDenied\nNotFound\nNotFound\n" + "InvalidArgument\n" * 6
    run_with_asan(tmp_path, source, expected)


def test_the_environment_and_the_working_directory_reach_the_child(tmp_path: Path) -> None:
    source = program(
        "let only = try await process.run('env', env={'SIGIL_A': 'y'}, inherit_env=false)",
        "print(text(only.stdout))",
        "let script = 'echo \"$SIGIL_A $(env | grep -c ^PATH=) $PATH\"'",
        "let added = try await process.run('sh', ['-c', script], env={'SIGIL_A': 'x', 'PATH': '/usr/bin:/bin'})",
        "print(text(added.stdout))",
        "let inherited = try await process.run('sh', ['-c', 'echo ${PATH:+set}'])",
        "print(text(inherited.stdout))",
        "let folder = try await process.run('pwd', cwd='/')",
        "print(text(folder.stdout))",
    )
    run_with_asan(tmp_path, source, "SIGIL_A=y\n\nx 1 /usr/bin:/bin\n\nset\n\n/\n\n")


def test_a_child_that_shares_stdout_prints_after_what_the_program_printed(tmp_path: Path) -> None:
    source = program(
        "print('before')",
        "let child = try await process.start('echo', ['child'])",
        "let status = try await process.wait(child)",
        "print('after')",
    )
    run_with_asan(tmp_path, source, "before\nchild\nafter\n")


def test_async_main_reports_a_process_error(tmp_path: Path) -> None:
    source = f"{PRELUDE}async fn main() -> Result[None, ProcessError]:\n"
    source += (
        "    let ran = try await process.run('no-such-program-sigil')\n    print('unreachable')\n    return Ok(None)\n"
    )
    for binary in binaries(tmp_path, source):
        result = run_asan_binary(binary)
        assert (result.returncode, result.stdout) == (1, "")
        assert result.stderr.startswith("process error [NotFound]: start 'no-such-program-sigil': ")


def test_path_lookup_skips_empty_and_relative_entries(tmp_path: Path) -> None:
    folder = tmp_path / "bin"
    folder.mkdir()
    script = folder / "sigil-found"
    script.write_text("#!/bin/sh\necho found\n")
    script.chmod(0o755)
    found = "fn found(result: Result[ProcessResult, ProcessError]) -> string:\n"
    found += "    return match result:\n        Ok(ran) => text(ran.stdout).trim()\n        Err(e) => `{e.reason}`\n\n"
    source = program(
        *(
            f"print(found(await process.run('sigil-found', env={{'PATH': '{path}'}})))"
            for path in (":", ":bin", "bin:", "", "bin", f":{folder}:")
        ),
        # A relative entry would name another file after the child changes its directory.
        "print(found(await process.run('sigil-found', cwd='/', env={'PATH': 'bin'})))",
        # A program with a '/' is found from the child's working directory.
        f"print(found(await process.run('./sigil-found', cwd='{folder}')))",
        prelude=found,
    )
    expected = "NotFound\n" * 5 + "found\nNotFound\nfound\n"
    for binary in binaries(tmp_path, source):
        # The program runs next to `bin`, so a relative entry would find the script.
        result = run_asan_binary(binary, cwd=tmp_path)
        assert (result.returncode, result.stdout) == (0, expected), result.stderr


def test_no_memory_for_the_environment_ends_the_program(tmp_path: Path) -> None:
    # Without a check, the child got only the variables before the one that did not fit.
    source = program("print(text((try await process.run('sh', ['-c', 'echo $SIGIL_LOST'])).stdout))")
    assert run_program(tmp_path, source, capture_native_output=True).stdout == "\n\n"
    library = tmp_path / "full.so"
    (tmp_path / "full.c").write_text(
        "#include <stdlib.h>\n#include <string.h>\n"
        "char *strdup(const char *text) {\n"
        '    if (strncmp(text, "SIGIL_LOST=", 11) == 0) return NULL;\n'
        "    char *copy = malloc(strlen(text) + 1);\n"
        "    return copy == NULL ? NULL : strcpy(copy, text);\n}\n"
    )
    subprocess.run(["cc", "-shared", "-fPIC", tmp_path / "full.c", "-o", library], check=True, timeout=60)
    result = subprocess.run(
        [tmp_path / "build/program"],
        env={**os.environ, "SIGIL_LOST": "kept", "LD_PRELOAD": str(library)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == -signal.SIGABRT
    assert (result.stdout, result.stderr) == ("", "Runtime error: out of memory\n")
