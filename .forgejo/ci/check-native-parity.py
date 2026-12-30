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


if __name__ == "__main__":
    check_report(Path(sys.argv[1]))
