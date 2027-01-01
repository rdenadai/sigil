---
sep: 110
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [testing, filesystem]
depends-on: [037, 056]
related: [054, 061]
---

# Test Snapshots

> **Status:** accepted on 2026-12-29. Implementation tracked in [#738](https://git.rdenadai.dev/rdenadai/sigil/issues/738).

## Motivation

[SEP-037](037-test-runner.md) runs tests and captures failures. Testing generated
text or serialized bytes currently requires each project to define its own
fixture paths, difference reports and update rules.

## Interfaces

Add a helper to `std.language.testing`. The interface is
`testing.golden(path: string, actual: Union[string, list[byte]]) -> Result[None, SnapshotError]`.
Use an explicit fixture path relative to the file declaring the test. The test
runner resolves it inside that directory and rejects absolute paths, directory
escapes and paths through symbolic links. A path names exactly one fixture file.

```sigil
import std.language.testing as testing

test 'renders a greeting':
    assert testing.golden('snapshots/greeting.txt', 'Hello!\n') matches Ok(_)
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

Enable explicit updates with `sigil test <file> --update-snapshots`.
Default runs use read-only comparison, including in
CI. The runner records candidate updates while executing and
starts applying them only after the selected tests finish without unrelated
failures. Snapshot differences or missing files in update mode are candidate
updates. Conflicting candidates for one path fail before writes begin.
Each file uses atomic replacement in its own directory. If a write fails,
stop and report what was committed and what was pending.

The same option works on `sigilc --test`. Require one explicit test file
and existing fixture directories. Reject updates with a directory selector
or when CI is nonempty, including under a filter. The project CI must set
CI explicitly. Keep ordinary runs read-only regardless of environment.
An update with zero selected tests fails without creating files.

## Complete example

For a test declared in `tests/render_test.sl`, create the directory
`tests/snapshots/` and run the following locally.

```sh
sigil test tests/render_test.sl --update-snapshots
sigil test tests/render_test.sl
```

The first run creates `tests/snapshots/greeting.txt` containing seven
bytes including the newline. The second run passes without writing.
Change the expected fixture from `Hello!` to `Hello?`, preserving its
newline. A normal run now reports the first mismatch and exits nonzero.

```text
renders a greeting
snapshots/greeting.txt  Mismatch at byte 5
expected 0x3f
actual   0x21
```

Run the update command again to accept the new output. Review the fixture
diff in version control. Unselected tests and abandoned fixtures are never
deleted. An unchanged fixture keeps its modification time.

## Error and update contract

`SnapshotError` contains `reason`, relative `path`, `message` and
`offset: Option[int64]`. Reasons are Missing, Mismatch, InvalidPath,
NoTest, PropertyTest and Io. A length-only mismatch uses the shorter
length as the zero-based byte offset. Indicate EOF on that side. Bound
each excerpt to 64 bytes before escaping control characters. Preserve
the existing runner's JSON envelope and encode the same diagnostic data
without ANSI sequences.

During update a valid differing or missing fixture queues its complete
owned bytes and returns `Ok(None)` so the surrounding assertion can
continue. Invalid paths and I/O errors remain errors. Register the value
of every call, including matching fixtures, to detect differing candidates
for the same path independently of call order. Identical values coalesce.
Conflicts, crashes, failed tests and cancellation before commit abort all
queued changes and fail the run. Report counts of created, replaced and
unchanged files only after applying updates.

## Implementation notes and performance

Resolve paths from the declaring test even through imported helpers.
Disallow empty paths, absolute and drive-relative names, NUL, dot and
parent components. Anchor traversal to open directories and refuse links
at every step. Require regular files and reject multiple hard links for
updates. Restrict update destinations to a `snapshots/` subtree under
the declaring test to prevent accidental replacement of source files.
Read-only comparisons accept any permitted relative fixture.

### Exclusive update destinations

A test in `tests/` can request `snapshots/nested/snapshots/a.txt` while
a test in `tests/snapshots/nested/` requests `snapshots/a.txt`. Both
target the same directory entry. Locking each declaring directory would
let both writers proceed.

1. During comparison retain the open parent directory, its stable filesystem
   identity, the destination name under filesystem equality rules and the
   observed state, including absence. This identifies a destination before
   creation and across atomic replacement. Coalesce identical candidates
   for one destination and reject differing bytes before writing.
2. Once all candidates are known, sort distinct destination keys by parent
   identity then normalized name. Acquire a nonblocking exclusive OS lock
   for each in that order. Both runners use the same lock domain. A backend
   may lock each distinct destination parent once instead, serializing sibling
   updates too. Never lock only the file being replaced. On contention,
   release all acquired locks and fail the run before publishing anything.
3. Under all locks, repeat the anchored no-follow traversal and verify
   parent identities, file identities, regular-file and link-count checks,
   and the original bytes or absence for every candidate. A changed
   destination, including a file that appeared after comparison, aborts
   the entire batch before replacement. Include unchanged candidates.
4. Stage changed files in their respective destination directories. Rename
   in key order through the verified handles. Hold locks through completion
   or cleanup of uncommitted files. Release them on every exit.

Fail closed if identity, alias detection, safe traversal or locking cannot
be guaranteed. These locks coordinate participating runners. An external
writer ignoring the locks can still race a replacement. Atomicity is per
file. Parallel readers may observe different generations of different files.

### Cost

Compare existing fixtures in chunks with bounded scratch beyond the
caller's bytes. Update mode may spool owned data to private temporary
storage. Account for O(total candidate bytes) storage and O(paths)
metadata plus retained parent handles. Ordering p paths costs O(p log p).
Benchmark first-byte, final-byte and equal comparisons on small
fixtures and large binary files in `tests/benchmarks/`. Report throughput,
peak memory and temporary disk usage for ordinary and update runs.

## Decisions and alternatives considered

Explicit paths survive test renames. Automatic rewriting on ordinary runs
would hide regressions. Delayed commit allows a later unrelated assertion
to veto the batch. Keep property-based fixtures, automatic pruning and
cross-file transactions outside this design.

## Validation

Test both runners for missing files, a one-byte difference, line endings,
arbitrary bytes, Unicode, length-only mismatches and bounded diagnostics.
Check filtered selections, conflicting updates, aliases, symbolic links,
concurrent runs, parent traversal, read-only media, inherited CI settings
and interruption during replacement. Verify that normal runs perform no
writes and unrelated failures preserve all original fixtures. Race the two
runners on the overlapping paths above, both absent and existing. Request
two destinations in opposite orders. Check contention, stale comparisons
after a competing commit, independent directories, crash recovery and
release of all locks after a failed replacement.

## Revision history

### Update — 2026-12-28

- Added explicit snapshot updates with read-only defaults and CI protection.
- Replaced per-test-directory locking with ordered destination locks so overlapping
  fixture trees cannot publish competing updates.
- Indexed the proposal under `testing`, `filesystem` and recorded prerequisites for
  implementation planning.

### Update — 2026-12-29

- Accepted opt-in snapshots. Existing test runs never update fixtures.

### Update — 2027-01-01

- Wrote the example with `assert matches`, as
  [SEP-122](122-unified-test-api.md) removed `assert_matches`.
