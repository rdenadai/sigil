"""Programs without `main`: docs/examples/01-basics/11-script-without-main.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_top_level_statements_run_in_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """import std.system.env
class Counter:
    pub count: int32 = 0
    pub fn add(self) -> int32:
        self.count := self.count + 1
        return self.count
let args = std.system.env.args()
let names: list[string] = [`a{1}`]
names.append(`b{len(args)}`)
let counter = Counter()
counter.add()
print(names)
print(counter.add())
let text = 'one'
text := `{text} two`
print(text)
""",
        "[a1, b0]\n2\none two\n",
    )


def test_a_script_imports_modules_and_reports_runtime_errors(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app/side.sl").write_text("export let value = [1]\nprint('module')\n")
    script = tmp_path / "script.sl"
    script.write_text("from app.side import value\nprint('script')\nprint(value.get(3))\n")
    result = compile_program(script, tmp_path / "build", "--run")
    assert result.returncode == 1
    assert result.stdout == "module\nscript\n"
    assert "index 3 out of range" in result.stderr


@pytest.mark.parametrize("place", ["entry", "exported", "imported"])
def test_a_c_object_can_hold_main(tmp_path: Path, place: str) -> None:
    c_object = tmp_path / "host.c"
    c_object.write_text('#include <stdio.h>\nint twice(int);\nint main(void) { printf("%d\\n", twice(4)); }\n')
    library = tmp_path / "library.sl"
    function = "extern 'C' fn twice(value: int32) -> int32:\n    return value * 2\n"
    library.write_text({"entry": function, "exported": f"export {function}", "imported": "import inner\n"}[place])
    (tmp_path / "inner.sl").write_text(function)
    result = compile_program(library, tmp_path / "build", "--run", f"--link-arg={c_object}")
    assert (result.returncode, result.stdout) == (0, "8\n"), result.stderr
