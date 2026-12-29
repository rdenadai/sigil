"""Run the existing end-to-end fixtures against the standalone compiler."""

import subprocess
from pathlib import Path


def compile_program(
    compiler: Path,
    program: Path,
    build_dir: Path,
    options: tuple[str, ...],
    *,
    input_data: str,
    timeout: float,
    cwd: Path,
) -> subprocess.CompletedProcess[str]:
    flags = list(options)
    arguments: list[str] = []
    if "--" in flags:
        separator = flags.index("--")
        arguments = flags[separator + 1 :]
        flags = flags[:separator]
    test = "--test" in flags
    run = "--run" in flags
    flags = [flag for flag in flags if flag not in {"--test", "--run"}]
    executable = not any(flag.startswith("--emit") and flag != "--emit=exe" for flag in flags)
    if executable and "--keep-intermediates" not in flags:
        flags.append("--keep-intermediates")
    command = [
        str(compiler.resolve()),
        "test" if test else "build",
        "--build-dir",
        str(build_dir),
        *flags,
        str(program),
    ]
    compiled = subprocess.run(
        command, cwd=cwd, input=input_data if test else "", text=True, capture_output=True, timeout=timeout, check=False
    )
    if compiled.returncode != 0 or not run or test:
        return compiled
    binary = build_dir / program.stem
    result = subprocess.run(
        [str(binary), *arguments],
        cwd=cwd,
        input=input_data,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    # This harness emulates sigilc --run, whose exit status is the child's low byte.
    result.returncode &= 0xFF
    result.stdout = compiled.stdout + result.stdout
    result.stderr = compiled.stderr + result.stderr
    return result
