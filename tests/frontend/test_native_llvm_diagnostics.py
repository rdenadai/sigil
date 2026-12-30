"""Exercise the actual LLVM boundary with IR the source analyzer cannot produce."""

from pathlib import Path
import re
import subprocess

import pytest

from src.frontend.build import prepare_sources

PROBE = """from codegen_llvm import llvm_object
from codegen_literals import float_constant

fn main() -> None:
    print(float_constant('nan'))
    print(float_constant('-nan'))
    let ir = 'define i32 @bad() { entry: br label %next next: %n = phi i32 [ 1, %next ] ret i32 %n }'
    match llvm_object(ir, 'bad.o'):
        Ok(_) => print('unexpected success')
        Err(problem) => print(problem.message)
    match llvm_object('define i32 @good() { ret i32 42 }', 'good.o'):
        Ok(_) => print('valid')
        Err(problem) => print(problem.message)
"""


@pytest.mark.e2e
def test_native_llvm_reports_the_invalid_instruction_and_preserves_nan_sign(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    compiler, env = standalone_linker
    # Link the probe to the same LLVM installation as the standalone compiler.
    libraries = subprocess.check_output(["ldd", compiler], text=True)
    llvm = re.search(r"^\s*(?:libLLVM\S* => )?(/.*?/libLLVM\S*) \(", libraries, re.MULTILINE)
    assert llvm, libraries
    prepare_sources(tmp_path, llvm=True)
    source = tmp_path / "probe.sl"
    source.write_text(PROBE, encoding="utf-8")
    subprocess.run(
        [compiler, "build", "--build-dir=out", f"--link-arg={llvm[1]}", source],
        check=True,
        cwd=tmp_path,
        env=env,
        timeout=90,
    )
    output = subprocess.check_output([tmp_path / "out/probe"], cwd=tmp_path, env=env, text=True, timeout=30)
    assert output.splitlines()[:2] == ["0x7FF8000000000000", "0xFFF8000000000000"]
    assert "Generated LLVM IR failed verification:" in output
    assert "%n = phi i32" in output
    assert not (tmp_path / "bad.o").exists()
    assert output.endswith("valid\n")
    assert (tmp_path / "good.o").stat().st_size > 0
