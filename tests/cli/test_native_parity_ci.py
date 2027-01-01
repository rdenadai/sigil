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


def test_cli_gate_checks_each_direct_command_including_parameterized_cases(tmp_path: Path) -> None:
    check_commands = run_path(str(Path(__file__).parents[2] / ".forgejo/ci/check-native-parity.py"))["check_commands"]
    report = tmp_path / "commands.xml"
    suite = ET.Element("testsuite")
    for name, modes in [
        ("test_invalid_emit_combinations", "legacy"),
        ("test_library_rejects_main", "legacy"),
        ("test_library_rejects_what_ends_the_program", "legacy"),
        ("test_header_only_skips_codegen", "legacy"),
        ("test_header_renames_parameters_that_c_reserves", "legacy"),
        ("test_a_library_module_checks_but_does_not_build", "legacy"),
        ("test_test_only_entry_suggests_the_test_command", "run"),
        ("test_solver_diagnostic_identifies_the_source_obligation[assert]", "check"),
        ("test_new_creates_a_project_that_checks_and_is_formatted", "new,check,fmt"),
        ("test_stdin_that_is_not_utf8_is_an_error", "fmt"),
        ("test_formats_files_in_place_and_leaves_clean_files_alone", "fmt"),
        ("test_config_error_points_into_the_manifest", "lint"),
        ("test_denied_rule_exits_1", "lint"),
        ("test_public_discovery_checks_declarations_outside_test_suffix", "test"),
        ("test_compile_errors_name_the_file_by_its_path", "legacy"),
        ("test_test_uses_the_runner", "test"),
        ("test_json_has_the_verify_stage[int8]", "legacy"),
        ("test_json_has_the_verify_stage[int32]", "legacy"),
    ]:
        case = ET.SubElement(suite, "testcase", name=name)
        observed = ",".join(f"native.{mode}" for mode in modes.split(","))
        prop = ET.SubElement(ET.SubElement(case, "properties"), "property", name="sigil.commands", value=observed)
    tree = ET.ElementTree(suite)
    tree.write(report)
    check_commands(report)
    for wrong in ("", "native.build", "native.legacy,python.src.main"):
        prop.set("value", wrong)
        tree.write(report)
        with pytest.raises(SystemExit, match="Unexpected compiler commands"):
            check_commands(report)
    suite.remove(case)
    ET.SubElement(suite[0], "skipped")
    tree.write(report)
    with pytest.raises(SystemExit, match="did not pass"):
        check_commands(report)
    suite.remove(suite[0])
    tree.write(report)
    with pytest.raises(SystemExit, match="Missing native CLI tests"):
        check_commands(report)


def test_package_gate_requires_direct_native_operations(tmp_path: Path) -> None:
    check_packages = run_path(str(Path(__file__).parents[2] / ".forgejo/ci/check-native-parity.py"))["check_packages"]
    report = tmp_path / "packages.xml"
    suite = ET.Element("testsuite")
    for name, commands in [
        ("test_a_changed_cache_fails", "native.fetch,native.fetch.locked"),
        ("test_a_moved_tag_keeps_the_locked_commit", "native.fetch,native.fetch.locked"),
        ("test_lock_is_kept_until_update", "native.fetch,native.update"),
        ("test_every_member_uses_the_lock_file_of_the_root[app]", "native.fetch,native.check"),
        ("test_the_root_can_be_a_package_too", "native.tree,native.check"),
        ("test_a_version_is_published_once", "native.publish"),
        ("test_add_and_remove_edit_the_manifest", "native.add,native.remove"),
    ]:
        case = ET.SubElement(suite, "testcase", name=name)
        prop = ET.SubElement(ET.SubElement(case, "properties"), "property", name="sigil.commands", value=commands)
    tree = ET.ElementTree(suite)
    tree.write(report)
    check_packages(report)
    prop.set("value", "native.add")
    tree.write(report)
    with pytest.raises(SystemExit, match="Unexpected compiler commands"):
        check_packages(report)
    suite.remove(case)
    tree.write(report)
    with pytest.raises(SystemExit, match="Missing native CLI tests"):
        check_packages(report)
