"""Deep calls must pass object emission as well as semantic checking."""

from pathlib import Path

import pytest

from tests.frontend.native_linker import invoke


@pytest.mark.e2e
@pytest.mark.parametrize("depth", [600, 1998])
@pytest.mark.parametrize("flags", [(), ("--optimize",)])
def test_compile_deep_calls(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, depth: int, flags: tuple[str, ...]
) -> None:
    source = tmp_path / "nested.sl"
    calls = "step(" * depth + "0" + ")" * depth
    source.write_text(
        f"fn step(value: int32) -> int32:\n    return value + 1\nlet b = {calls}\nfn main():\n    print(b)\n",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", *flags, str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, f"{depth}\n", "")
