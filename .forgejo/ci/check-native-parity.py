"""Reject an incomplete run of the compiler adapter suite."""

from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def check_report(report: Path) -> None:
    required = {
        "test_lexer_and_parser_keep_source_positions",
        "test_nested_declarations_fail_in_the_module_graph",
        "test_standalone_build_and_run_use_the_native_linker",
        "test_native_preparer_matches_stage_zero",
    }
    passed = set()
    permission_skip = False
    for case in ET.parse(report).iter("testcase"):
        name = case.attrib["name"]
        if case.find("error") is not None or case.find("failure") is not None:
            raise SystemExit(f"Native parity failed in {name}")
        skipped = case.find("skipped")
        if skipped is not None:
            reason = skipped.get("message", "")
            if (
                not permission_skip
                and name == "test_native_unwritable_lock_keeps_project"
                and reason == "this account can write in read-only directories"
            ):
                permission_skip = True
                continue
            raise SystemExit(f"Unexpected native parity skip in {name} ({reason})")
        passed.add(name.partition("[")[0])
    if missing := required - passed:
        raise SystemExit(f"Missing native parity tests {sorted(missing)}")
    print(f"Native parity passed with {int(permission_skip)} permission skips")


def check_commands(report: Path) -> None:
    """Check the public CLI fixtures separately from Python-only toolchain mocks."""
    required = {
        "test_invalid_emit_combinations": {"native.legacy"},
        "test_library_rejects_main": {"native.legacy"},
        "test_library_rejects_what_ends_the_program": {"native.legacy"},
        "test_header_only_skips_codegen": {"native.legacy"},
        "test_header_renames_parameters_that_c_reserves": {"native.legacy"},
        "test_a_library_module_checks_but_does_not_build": {"native.legacy"},
        "test_test_only_entry_suggests_the_test_command": {"native.run"},
        "test_solver_diagnostic_identifies_the_source_obligation": {"native.check"},
        "test_json_has_the_verify_stage": {"native.legacy"},
        "test_new_creates_a_project_that_checks_and_is_formatted": {"native.new", "native.check", "native.fmt"},
        "test_stdin_that_is_not_utf8_is_an_error": {"native.fmt"},
        "test_formats_files_in_place_and_leaves_clean_files_alone": {"native.fmt"},
        "test_config_error_points_into_the_manifest": {"native.lint"},
        "test_denied_rule_exits_1": {"native.lint"},
        "test_public_discovery_checks_declarations_outside_test_suffix": {"native.test"},
        "test_compile_errors_name_the_file_by_its_path": {"native.legacy"},
        "test_test_uses_the_runner": {"native.test"},
    }
    verify_launches(report, required)


def check_packages(report: Path) -> None:
    """Verify the selected compiler ran each package operation, including negative cases."""
    verify_launches(
        report,
        {
            "test_add_and_remove_edit_the_manifest": {"native.add", "native.remove"},
            "test_a_changed_cache_fails": {"native.fetch", "native.fetch.locked"},
            "test_a_moved_tag_keeps_the_locked_commit": {"native.fetch", "native.fetch.locked"},
            "test_lock_is_kept_until_update": {"native.fetch", "native.update"},
            "test_every_member_uses_the_lock_file_of_the_root": {"native.fetch", "native.check"},
            "test_the_root_can_be_a_package_too": {"native.tree", "native.check"},
            "test_a_version_is_published_once": {"native.publish"},
        },
    )


def verify_launches(report: Path, required: dict[str, set[str]]) -> None:
    seen = set()
    for case in ET.parse(report).iter("testcase"):
        name = case.attrib["name"].partition("[")[0]
        if name not in required:
            continue
        if any(case.find(tag) is not None for tag in ("failure", "error", "skipped")):
            raise SystemExit(f"Native CLI case did not pass: {name}")
        commands = case.find("properties/property[@name='sigil.commands']")
        observed = set(commands.get("value", "").split(",")) if commands is not None else set()
        if not required[name] <= observed or any(command.startswith("python.") for command in observed):
            raise SystemExit(f"Unexpected compiler commands in {name}: {sorted(observed)}")
        seen.add(name)
    if missing := required.keys() - seen:
        raise SystemExit(f"Missing native CLI tests {sorted(missing)}")
    print(f"Verified direct standalone launches in {len(seen)} CLI tests")


if __name__ == "__main__":
    check_report(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        check_commands(Path(sys.argv[2]))
    if len(sys.argv) > 3:
        check_packages(Path(sys.argv[3]))
