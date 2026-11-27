"""Check that the effects CI gate rejects incomplete sanitizer coverage."""

import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
REQUIRED = (
    "tests/e2e/effects/test_cps.py::test_dynamic_cps_clones_parameterized_frame_for_each_resume",
    "tests/e2e/effects/test_ownership.py::test_multi_shot_finally_mutates_shared_heap_for_clones_and_original",
    "tests/e2e/effects/test_control_flow.py::test_sequential_performs_run_finally_per_branch_and_original",
    "tests/e2e/effects/cps/flow/clauses/try_finally/test_finally.py::test_clause_finally_runs_after_completed_resume",
)


def test_effects_ci_gate_rejects_missing_sanitizer_group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workflow = (ROOT / ".forgejo/workflows/python-tests.yml").read_text(encoding="utf-8")
    script = textwrap.dedent(workflow.split("          python - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])
    cases = []
    for node in REQUIRED:
        path, _, name = node.partition("::")
        classname = path.removesuffix(".py").replace("/", ".")
        cases.append(f'<testcase classname="{classname}" name="{name}"/>')
    (tmp_path / "effects.xml").write_text("<testsuite>" + "".join(cases) + "</testsuite>", encoding="utf-8")
    (tmp_path / "asan-runs.log").write_text(REQUIRED[0] + "\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    with pytest.raises(AssertionError, match="Required AddressSanitizer"):
        exec(compile(script, "effects-gate", "exec"), {})

    (tmp_path / "asan-runs.log").write_text("\n".join(REQUIRED) + "\n", encoding="utf-8")
    exec(compile(script, "effects-gate", "exec"), {})
