---
sep: 110
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Test Snapshots

> **Status:** proposed. Answers [#738](https://git.rdenadai.dev/rdenadai/sigil/issues/738).

## Motivation

[SEP-037](037-test-runner.md) runs tests and captures failures. Testing generated
text or serialized bytes currently requires each project to define its own
fixture paths, difference reports and update rules.

## Proposed interface

Add a helper to `std.language.testing`. The candidate interface is
`testing.golden(path: string, actual: Union[string, list[byte]]) -> Result[None, SnapshotError]`.
Use an explicit fixture path relative to the file declaring the test. The test
runner resolves it inside that directory; reject absolute paths, directory
escapes and paths through symbolic links. A path names exactly one fixture file.

```sigil
import std.language.testing as testing

test 'renders a greeting':
    assert_matches(testing.golden('snapshots/greeting.txt', 'Hello!\n'), Ok(_))
```

## Comparison

Compare UTF-8 bytes for text and the original buffer for bytes. Keep line
endings, encoding and trailing newlines significant. The helper neither
normalizes the data nor decides what counts as a meaningful difference.
Missing fixtures fail as `Missing`. A mismatch reports the first differing
byte or first different length, with a bounded diagnostic excerpt. Text
diagnostics may add location data without changing comparison. Filesystem
errors and invalid paths have separate reasons. Keep each error actionable
without dumping the whole fixture or exposing unrelated contents.

The runner supplies the test's source path through its existing test context.
A call outside a selected test returns a typed error. Initially reject use in a
property test: each generated case would otherwise compete for the same
fixture. Capture order must not affect the results of independent tests.

## Updates

Evaluate an explicit `sigil test <file> --update-snapshots` mode for a later
step of the same design. Default runs use read-only comparison, including in
CI. The runner owns writes; it records candidate updates while executing and
starts applying them only after the selected tests finish without unrelated
failures. Snapshot differences or missing files in update mode are candidate
updates. Conflicting candidates for one path fail before writes begin.
Each file uses atomic replacement in its own directory. If a write fails,
stop and report what was committed and what was pending.

Start with an existing fixture directory, a user-selected test file and one
process writing that directory. Normal parallel test execution remains
read-only. A second update invocation targeting the same fixtures must be
rejected or serialized. Approve the update workflow and its locking before
enabling writes. The comparison helper can be reviewed independently.

## Validation

Test missing files, a one-byte difference, changed line endings, arbitrary
bytes, Unicode and bounded reporting for large values. Verify that normal
runs never write, that conflicting updates fail before writes, and that
an unrelated failing assertion leaves fixtures unchanged. Validate outputs
and failures in the reference and native runners. Keep generated benchmark
data under #701 and test doubles on the existing effects or callable APIs.
