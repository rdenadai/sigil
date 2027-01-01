---
sep: 121
status: accepted
proposed: 2026-12-29
approved: 2027-01-01
implemented:
superseded-by:
categories: [toolchain, testing]
depends-on: [044, 056, 063]
related: [037, 069]
---

# Sigil Factory

> **Status:** accepted on 2027-01-01, not implemented. A local development tool written in Sigil. The commands below describe the
> proposed interface. No change to the language, compiler CLI or standard library is required.

## Motivation

A maintainer asks a coding agent to fix a diagnostic. The agent reproduces the problem, edits two
files and runs the tests. The conversation ends. A second session finds a changed worktree and a
message saying the tests passed. Which revision passed? Did the agent run the regression test or
the whole suite? What remains for a reviewer?

A small command-line tool can answer these questions from the repository and local records.
The same person or agent that calls the tool investigates the problem, writes the plan, edits the
files and interprets failures. Factory never calls a model. Running it from a terminal and running
it from an agent have the same effects.

This also exercises Sigil's command-line arguments, JSON records, file operations and child processes
in a maintained application outside the compiler.

## Proposed interfaces

Install a standalone executable called `factory` from `tools/factory/`. A run tracks one change in
one worktree. The first version supports Linux and one active run per repository. No daemon,
provider account, queue or remote issue tracker is needed.

## Complete examples

An agent saves the request in a local file and proposes the following plan. The diagnostic is a
hypothetical regression.

```json
{
  "schema_version": 1,
  "title": "Preserve the diagnostic code in JSON output",
  "allowed_files": ["src/compiler/sigil/driver/compiler_diagnostics.sl", "tests/frontend/test_native_json.py"],
  "requirements": [
    {
      "id": "R1",
      "expected": "Invalid input returns an error and the expected diagnostic code.",
      "checks": ["cli-diagnostics"]
    },
    {
      "id": "R2",
      "expected": "Valid input still produces an empty diagnostics array.",
      "checks": ["cli-diagnostics", "human-review"]
    }
  ]
}
```

The caller runs these commands from the repository. Here `F-0042` is the ID returned by `init`.

```sh
factory doctor --json
factory init --base origin/main --spec request.md --json
factory plan F-0042 --file plan.json --json
factory status F-0042 --json
```

The caller shows the maintainer the resolved base, scope, checks and risks before editing. Once
authorized, it creates a workspace and checks the unmodified base.

```sh
factory workspace F-0042 --branch fix/cli-json-diagnostic --json
factory validate F-0042 --profile baseline --json
```

The caller adds the regression test in the returned worktree and runs the focused check. It inspects
the failure, makes the fix and repeats the check. Factory keeps both results.

```sh
factory validate F-0042 --profile focused --json
factory validate F-0042 --profile standard --json
factory report F-0042 --format markdown
```

A second session can run `factory status --json` to find the run, then `factory report F-0042 --json`
to see what remains. Before opening a pull request the caller runs
`factory validate F-0042 --profile final --json` on the final candidate. Committing, publishing,
merging, promoting a compiler and deleting worktrees remain separate decisions outside Factory.

### Command contract

| Command | Effect |
|---|---|
| `doctor` | Report repository identity, local refs, tool versions, installed policy, lock support and available execution profiles. Distinguish planning from validation capability. |
| `init --base REF --spec FILE` | Resolve the ref once to a full commit ID and copy the local request into a new run. Alternatively use `--sep NNN` to read a proposal at that commit. |
| `plan ID --file FILE` | Validate, store and hash the exact plan bytes. Replacing a plan requires `--replace --revision N` against the current revision. |
| `workspace ID --branch NAME` | Use the repository's configured worktree helper. Verify the returned root, branch, clean state and exact base before accepting it. |
| `workspace ID --attach PATH` | Adopt an existing clean worktree of the same repository at the pinned base. Refuse the main checkout and a worktree bound to another active run. |
| `status [ID]` | List runs or inspect one, including current revision, scope, workspace, last result and next action. |
| `validate ID --profile NAME` | Check scope, run the selected trusted checks and record evidence. Stop at the first required failure. |
| `report ID` | Inspect the current candidate and render the plan, diff summary, checks, logs, stale results and outstanding review items, even after a failure. |
| `close ID --reason reviewed` | Archive the run and release the active slot. Also accepts `abandoned`. Preserve the worktree and evidence in both cases. |

The caller supplies exactly one input source. For a SEP, check the three-digit ID against the
[index](README.md#sep-index) and frontmatter. Allow implementation of an accepted design, continuation of work in progress or a
specified incomplete part of a partial one. Use an explicit maintenance request for an existing
feature. Other proposal states allow investigation only. A proposal in this state cannot authorize
its own implementation.

Reject unknown schema versions, unknown keys at any depth, duplicate IDs, empty requirements,
unknown checks and inputs over 256 KiB. Check keys before converting to typed records because
`json.parse_as` ignores extra fields. Accept only exact repository-relative file names. A plan
can request additional registered checks. It cannot change the required set or supply commands,
environment variables or shell fragments.

## Error handling

The default is human-readable text. `--json` writes one UTF-8 object to stdout, including on failure.
Progress goes to stderr. `report` also accepts `--format markdown` instead of `--json`.

```json
{
  "schema_version": 1,
  "ok": false,
  "run_id": "F-0042",
  "revision": 6,
  "state": "changes_requested",
  "data": {
    "profile": "focused",
    "gate_id": "cli-diagnostics",
    "process_exit": 1,
    "log": "checks/006/cli-diagnostics.log"
  },
  "error": {"code": "GATE_FAILED", "message": "The diagnostic test failed."},
  "next_action": "inspect_log"
}
```

Keep all envelope fields, using null where a field does not apply. The status of the requested
command determines `ok`. A successful report can describe a failed validation. Treat `next_action`
as an informational identifier. Never execute it as a command.

| Exit | Meaning |
|---|---|
| 0 | Command completed |
| 2 | Invalid arguments or input |
| 3 | Lock busy, stale revision or invalid transition |
| 4 | Scope, integrity or policy violation |
| 5 | A check ran and failed |
| 6 | Infrastructure error, timeout or interruption |

## Semantics

### Run state and recovery

A run moves from `created` to `planned`, `workspace_ready` and `baseline_passed`. Record
`validating` with the intended operation before launching checks. A failed baseline blocks work.
A failing candidate check records `changes_requested`. A successful focused check allows standard
validation. Only a complete standard pass on the current candidate makes it `review_ready`.
Record a final pass separately. Neither result grants human approval.

Keep a private directory per run under `$XDG_STATE_HOME/sigil-factory`, falling back to
`~/.local/state/sigil-factory`. Key the repository by its resolved common Git directory. Use mode
0700 for directories and 0600 for files. Keep the request, versioned plans, `state.json`, an
append-only `events.jsonl` and check logs. Exclude conversations, credentials and environment dumps.

Serialize mutations with an exclusive repository lock and check the revision under the lock.
Use atomic snapshot replacement and a numbered pending event in the snapshot. On recovery, append
a missing event once or detect that it was already written. Block on inconsistent history.
An interrupted workspace creation must reconcile the actual Git state before retrying. Repeating a
successful request for the same workspace returns its existing path. Never reset or remove local
work during recovery. Only a stable run can be closed.

### Candidate identity

Compare the pinned base against the complete candidate, including staged and unstaged edits, new
files, deletions, renames and file modes. Use NUL-delimited Git output and a temporary index. Leave
the user's index untouched. Reject path traversal, symlinks in changed paths, new submodules and
out-of-scope changes. Protect the policy, Factory sources, agent instructions, CI, dependency locks,
test configuration and reviewed baselines. Changes to these need a separate maintenance workflow.

Record the base, HEAD, candidate tree ID, plan digest, policy digest and tool versions. Check them
again when validation ends and when producing a report. A changed candidate invalidates candidate
results. A changed plan, policy or relevant environment also invalidates the baseline. A new base
requires a new run. Keep invalidated evidence as history, clearly marked stale.

### Checks

The installed policy maps IDs to argument vectors, working directories, deadlines and required
tools. The initial profiles follow [the contributor instructions](../../AGENTS.md). Review policy
changes when those instructions change.

| Profile | Required evidence |
|---|---|
| `baseline` | Build the compiler from a clean copy of the pinned base and run the standard checks before editing. |
| `focused` | Build the candidate compiler and run the checks mapped to the task. For this example `cli-diagnostics` runs `uv run pytest tests/frontend/test_native_json.py -q` against that build. |
| `standard` | Run the focused checks, Ruff format and lint, fast pytest suite, reviewed mypy baseline and applicable area checks. |
| `final` | Require a current standard pass, then run the native, package, command-line, example and performance suites against the candidate compiler. |

The compiler written in Sigil is the default, so a check of compiler behavior runs against a build of
the candidate. The policy runs [`rebuild.sh`](../../src/compiler/bootstrap/README.md) with a pinned
release as the seed and passes the result to the tests, for example in `SIGIL_NATIVE_FRONTEND`. A
check that would use the installed release or the Python reference compiler cannot establish a result
about the candidate. The build is a recorded step with its own deadline, and its failure is a failed
check. The test runners are still in Python. When the tests are ported, the policy moves to
`sigil test`, `sigil fmt` and `sigil lint` without a change to the command contract.

Require parser example coverage, memory sanitizers or performance checks where the repository
requires them. Block uncovered areas and missing required tools. A skipped test cannot establish
a required result. Record the collected counts, skips, expected failures, duration, exit code or
signal and log location. Distinguish failure, timeout, infrastructure error and checks never run.
Show a requirement-to-check table in the report. A human must assess whether the assertions cover
the requirement. Keep `human-review` separate from executable checks.

### Trust boundary

A worktree separates edits. It shares Git metadata and does not isolate execution. Run tests on a
clean export of the candidate in a disposable environment with provisioned dependencies, no network,
no host credentials and no write access to the controller, run state or original checkout.
Keep the installed executable and matching policy outside the worktree. Build Factory with a pinned
release of the Sigil compiler and pin its lockfile. Candidate builds cannot promote themselves or
replace that release.

Pass arguments directly, drain both output streams concurrently and enforce time and output limits.
Check the exit status even when the process API succeeds. Require a supervisor that can terminate
descendants after cancellation or controller failure. If isolation is unavailable, allow planning
and inspection and return 6 for validation. Never substitute a caller's narrative for captured results.

A caller with the same system permissions can bypass the tool or alter its records. The records
support cooperative review. Independent enforcement requires protected CI and external permissions.
A caller resuming a run must confirm authorization if it cannot establish the maintainer's intent.

## Implementation notes

Use Sigil records and pure state transitions, with file access in `std.files.fs` or its async
counterpart in `std.files.io`. Launch the installed Git and test tools through `std.system.process`.
The supervisor and lock support are host requirements of the tool alone. Report their absence in
doctor and refuse operations that depend on them. No new compiler phase or runtime hook is needed.

## Performance and memory

Read status from the snapshot without scanning old logs. Constructing a clean export costs time
and disk space proportional to the bytes exported. Stream process output with bounded buffers and
a proposed 10 MiB cap per stream per check. On overflow terminate the process tree, preserve the
truncated log and return 6. Measure elapsed time, peak memory and disk usage on a small fixture
and a Sigil checkout. Compare with running the same checks directly on the same machine.
Check that doubling historical log volume does not require reading it to display status.

## Validation

Each step is a separate, reviewable change after acceptance. Exercise the CLI with temporary Git
repositories and deterministic test programs. Tests require neither a model nor a provider account.

1. **Local records.** Implement doctor, init, status and close in Sigil. Test concurrent writers,
   restart from a new process and interruption between snapshot and journal writes.
2. **Plan validation.** Add the versioned contracts and pure transitions. Reject an extra nested
   key, a stale replacement, an unknown check and a request outside the approved file list.
3. **Git workspace.** Support attach first, then creation. Test a moved remote ref, interrupted
   creation, new files, renames and a symlink escape. Verify the main checkout and index are intact.
4. **Validation.** Test a failing base, a failing regression followed by a fix, a timeout with a
   surviving grandchild, excessive output, a missing tool and a candidate edited during validation.
   Require containment tests before enabling real builds.
5. **Reporting and adoption.** Compare JSON and Markdown reports, including stale evidence.
   Add a portable skill and opt-in instructions for agents in a separate change. Pilot one small
   CLI regression and resume it in another session. Measure maintainer time and missed checks
   against comparable manual changes before expanding scope.

## Alternatives considered

- A skill alone can explain a workflow. Its instructions do not preserve a candidate's test results
  across sessions.
- An orchestrator launching several agents introduces provider credentials, retries and model
  selection. The caller already supplies the reasoning and editing capabilities.
- A compiler subcommand would tie the controller to the compiler under test. A separately installed
  binary lets the maintainer retain a known working version.

## Decisions

| Question | Decision and trade-off | Evidence needed |
| --- | --- | --- |
| How should Linux builds be isolated? | Use a disposable environment with process-tree supervision. This adds host requirements. | Demonstrate cleanup and sanitizer support on a real build. |
| How should callers install policy updates? | Version the executable and policy together. Updates require an explicit promotion. | Test rollback and rejection of mismatched versions. |
| Should the pilot create worktrees? | Start with attach. Enable creation once the helper can avoid copying private environment files. | Test a fixture containing a private environment file and a moving base ref. |

## Not included

Model adapters, agent orchestration, automatic retries, remote publication, credential management
and a workflow server are outside this proposal.

## Delivery and references

The tool is delivered in the steps of [Validation](#validation), starting with the local records.
This document introduces no executable, agent instructions or changes to CI.

Related designs and repository rules

- [SEP-044 — Child processes and shared buffers](044-process.md)
- [SEP-056 — Files and I/O buffers](056-files-and-io-buffers.md)
- [SEP-063 — JSON](063-json.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-29

- Adopt the [catalog and lifecycle rules](https://git.rdenadai.dev/rdenadai/sigil/pulls/759)
  for metadata, prerequisites and work in progress. The initial CLI remains a proposal.
- Specify log limits, validation measurements and worktree isolation decisions to make the
  pilot reviewable. There are no existing callers to migrate.

### Update — 2026-12-31

- The compiler written in Sigil became the default. The example plan now names files of that compiler,
  the profiles build the candidate compiler before testing it, and Factory itself is built with a
  pinned release. The command contract is unchanged and there are no existing callers to migrate.

### Update — 2027-01-01

- Accepted, with the three recommendations of the review: a disposable environment with process
  tree supervision for builds, executable and policy versioned together with explicit promotion,
  and a pilot that only attaches to an existing worktree. Status changed from `proposed` to
  `accepted`. Nothing is implemented yet, so there are no compatibility effects.
