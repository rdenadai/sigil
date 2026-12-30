"""Ensure that the adapter suite cannot go green with a missing compiler."""

from pathlib import Path
from runpy import run_path
import xml.etree.ElementTree as ET

import pytest


CHECK = run_path(str(Path(__file__).parents[2] / ".forgejo/ci/check-native-parity.py"))["check_report"]


def test_native_report_requires_each_stage(tmp_path: Path) -> None:
    report = tmp_path / "report.xml"
    suite = ET.Element("testsuite")
    for name in (
        "test_lexer_and_parser_keep_source_positions[example]",
        "test_nested_declarations_fail_in_the_module_graph[import]",
        "test_standalone_build_and_run_use_the_native_linker",
        "test_native_preparer_matches_stage_zero",
    ):
        ET.SubElement(suite, "testcase", name=name)
    tree = ET.ElementTree(suite)
    tree.write(report)
    CHECK(report)
    case = ET.SubElement(suite, "testcase", name="test_native_unwritable_lock_keeps_project")
    skip = ET.SubElement(case, "skipped", message="this account can write in read-only directories")
    tree.write(report)
    CHECK(report)
    skip.set("message", "requires a native Sigil compiler executable")
    tree.write(report)
    with pytest.raises(SystemExit, match="Unexpected native parity skip"):
        CHECK(report)
    suite.remove(case)
    suite.remove(suite[0])
    tree.write(report)
    with pytest.raises(SystemExit, match="Missing native parity tests"):
        CHECK(report)
