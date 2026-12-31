"""Opt-in pytest instrumentation for the paired suite. Record commands, never arguments or source."""

import os
from pathlib import Path
import sys

import pytest


_active: set[str] | None = None
_compiler = ""
_PUBLIC_COMMANDS = {
    "build",
    "run",
    "check",
    "test",
    "fmt",
    "lint",
    "legacy",
    "parse-wire",
    "semantic-wire",
    "new",
    "fetch",
    "add",
    "remove",
    "update",
    "tree",
    "publish",
}


def _observe(event: str, args: tuple) -> None:
    if event != "subprocess.Popen" or _active is None:
        return
    executable, argv, *_ = args
    if not isinstance(argv, (list, tuple)) or not argv:
        return
    if _compiler and os.fsdecode(executable) == _compiler:
        mode = str(argv[1]) if len(argv) > 1 else ""
        if mode not in _PUBLIC_COMMANDS:
            mode = "other"
        if mode == "fetch" and "--locked" in argv[2:]:
            mode = "fetch.locked"
        _active.add("native." + mode)
    elif "-m" in argv and os.fsdecode(executable) == sys.executable:
        index = argv.index("-m") + 1
        if index < len(argv) and argv[index] in {"src.cli", "src.main", "tests.e2e.prebuilt_compiler"}:
            _active.add("python." + argv[index])


def pytest_configure() -> None:
    global _compiler
    if name := os.environ.get("SIGIL_STANDALONE_E2E"):
        _compiler = str(Path(name).resolve())
    sys.addaudithook(_observe)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item):
    global _active
    _active = set()
    try:
        return (yield)
    finally:
        _active = None


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> None:
    item.user_properties.append(("sigil.nodeid", item.nodeid))
    item.user_properties.append(("sigil.commands", ",".join(sorted(_active or ()))))


def _read(report: Path) -> dict[str, tuple[str, str]]:
    import xml.etree.ElementTree as ET

    cases = {}
    for case in ET.parse(report).iter("testcase"):
        properties = {p.get("name"): p.get("value") for p in case.findall("properties/property")}
        node = properties.get("sigil.nodeid")
        if not node or node in cases:
            raise ValueError(f"Missing or duplicate test identity in {report}: {node!r}")
        status = "passed"
        if case.find("error") is not None:
            status = "error"
        elif case.find("failure") is not None:
            status = "failed"
        elif (skip := case.find("skipped")) is not None:
            status = "xfail" if skip.get("type") == "pytest.xfail" else "skipped"
        cases[node] = status, properties["sigil.commands"]
    if not cases:
        raise ValueError(f"No cases in {report}")
    return cases


def compare(directory: Path) -> int:
    from collections import Counter
    import csv

    reference, native = (_read(directory / f"{role}.xml") for role in ("reference", "native"))
    print("Reference", dict(Counter(result for result, _ in reference.values())))
    print("Native", dict(Counter(result for result, _ in native.values())))
    differences = 0
    invoked = 0
    with (directory / "cases.csv").open("w", newline="", encoding="utf-8") as output:
        rows = csv.writer(output)
        rows.writerow(["nodeid", "reference", "native", "reference_commands", "native_commands"])
        for node in sorted(reference.keys() | native.keys()):
            old, old_commands = reference.get(node, ("missing", ""))
            new, new_commands = native.get(node, ("missing", ""))
            rows.writerow([node, old, new, old_commands, new_commands])
            differences += old != new
            invoked += "native." in new_commands
    print(f"{differences} different outcomes, {invoked}/{len(native)} native-side cases with direct native launches")
    return int(differences != 0 or invoked == 0)


if __name__ == "__main__":
    raise SystemExit(compare(Path(sys.argv[1])))
