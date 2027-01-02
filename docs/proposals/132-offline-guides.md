---
sep: 132
status: proposed
proposed: 2027-01-02
approved:
implemented:
superseded-by:
categories: [toolchain, errors]
depends-on: [034, 042, 099]
related: [013, 037, 094, 122]
---

# Offline Documentation and CLI Guides

> **Status:** proposed. Design only.

## Motivation

A developer on a disconnected machine needs the syntax accepted by the
installed compiler, including defaults, effect requirements and remedies
for errors. Web documentation may describe a later release. Ship a small
versioned reference with the toolchain, searchable from any directory.

## Proposed interfaces

Extend the native `sigil` launcher. Commands are read-only, require no
project and accept `--format=json` as an alternative to plain text.

- `sigil guide` lists installed topic IDs and summaries. `sigil guide TOPIC`
  prints a short lesson with a complete example and related topics.
  Initial IDs are `start`, `types`, `effects`, `async`, `testing`,
  `ownership`, `matrices` and `packages`.
- `sigil doc NAME` looks up an exported module, type, function, builtin or
  member. Accept exact qualified names and unambiguous short names.
  Show the canonical path, import, signatures, defaults, type parameters and
  declared effects, plus summary, ownership, failure modes, availability and
  examples where a curated file gives them.
  A module lists exports. A type lists public members.
- `sigil doc --search TEXT` matches a nonempty literal substring of names
  or summaries with ASCII case folding. Sort exact names before prefixes
  before other matches, then by canonical ID. Return up to 50 matches
  with the total count. Never interpret a regex, file path or URL.
- `sigil explain CODE` accepts a registered diagnostic ID such as `E0300`.
  Include its meaning, a minimal failing example, correction and links to
  the relevant language rules. Existing diagnostic emission is unchanged.

Output is UTF-8. No pager, network access, project imports, execution of
examples or loading optional native libraries. No new effects.

### Docstrings

The prose of a symbol is written beside it, as a docstring. A docstring is a
string literal that is the first statement of a module or of the body of a
function, method, class, record, enum or protocol. It has no effect when the
program runs.

```sigil
fn area(side: int32) -> int32:
    '''Return the area of a square.

    The result is never negative.
    '''
    return side * side
```

The first line is the summary, and the rest is the body of the entry. The
common indentation and the blank lines at both ends are removed. `sigil fmt`
keeps the text as written.

`'''` opens a string literal that may span lines, ends at the next `'''`
and follows the escape rules of `'...'`. The lexer rejects it today, so no
program changes meaning. A one line `'...'` is a docstring too, and today
such a statement is already accepted and ignored.

## Complete examples

A developer has this `labels.sl` file:

```sigil
import std.files.fs as fs

fn main() -> None:
    print(fs.exists('labels.sl'))
```

From its directory, `sigil run labels.sl` prints `true`. Proposed queries:

```sh
sigil guide start
sigil doc std.files.fs.exists
sigil doc std.files.fs.write_text --format=json
sigil explain E0300
```

The second query shows `import std.files.fs as fs` and
`fn exists(path: string) -> bool`. The third includes `atomic: bool = false`
and `Result[None, IoError]`. Replacing the path with an integer makes the
call ill-typed. The explanation for E0300 illustrates matching the
argument to the expected type. `sigil doc std.files.fs.existz` fails
with exit 1 and suggests `std.files.fs.exists`.

## Semantics

Resolve the catalog relative to the active compiler installation, including
when invoked through a checkout launcher. Bind it to compiler revision,
stdlib revision, target and format version. Never select a file from the
working directory or another installation. The same command gives the
same content inside and outside a project. English is the initial locale.

Use stable canonical IDs. Preserve case for symbol lookup. Resolve a full
name first, then a unique suffix at a component boundary. On ambiguity
return sorted candidates and require qualification. Present all overloads
of a single symbol in declaration order. Label optional requirements and
platform restrictions without probing the host. Exclude proposed APIs
from reference entries. A guide may mention a proposal with a status label.

JSON always contains `schema` (`sigil.docs/1`), `revision`, `target`,
`kind` (`guide`, `symbol`, `search` or `diagnostic`), `query`, `total`,
`entries` and `error`. Each entry has string `id`, `title`, `summary`,
`body` and arrays of strings `signatures`, `examples`, `requirements`,
`related`. Use empty arrays for absent data. `error` is null on success
or an object with `reason`, `message` and `candidates`. Never mix terminal
styling or progress logs into JSON.

## Error handling

Exit 0 for a match or a successful search including zero hits, 1 for
`unknown` or `ambiguous`, 2 for `usage`, 3 for `missing_catalog`,
`invalid_catalog` or `version_mismatch`. Plain errors go to stderr, JSON
responses to stdout with the same status. No silent online fallback.
For example:

```text
unknown symbol 'std.files.fs.existz'
Did you mean std.files.fs.exists?
```

A damaged catalog leaves build, run, test and ordinary help usable.
Recommend reinstalling the matching distribution on a version mismatch.

## Implementation notes

Generate the index in Sigil during release assembly. Signatures, imports,
defaults and effects come from the analyzer, summaries and bodies of symbols
from their docstrings, and codes from the diagnostic registry. Guides and the
explanations of codes are curated Markdown, since no declaration holds them.
Examples come from `docs/examples`, which are tested.
Snippets of `docs/lang` are not tests and may describe proposed features, so
they do not enter the catalog. Validate cross-links, stable IDs, documented
defaults and examples against that build. Preserve explicit effect and
ownership notes. Fail
packaging on duplicate IDs or undocumented mandatory topics. Install
`share/sigil/docs/catalog.v1` in the same transaction as the compiler,
which changes the bundle, install and release scripts in the first
milestone.
Use a length-checked sorted directory and bounded entry reads. No Python
runtime, SQLite dependency, HTML engine or network service is needed.

## Performance and memory

For N IDs and B bytes of text target O(log N + output) exact lookup and
O(B) worst-case search. Include a reverse component index for short names.
Measure cold and warm queries against `sigil --help` under
`tests/benchmarks/offline_docs/`. Target under 50 ms warm median on the
reference host and under 16 MiB additional peak RSS for an exact lookup.
Report installed bytes, platform, compiler, LLVM, CPU, median and p95
across 30 processes per normal and optimized build. Targets are provisional.

## Alternatives considered

Embedding all prose inflates every binary. A matching sidecar keeps
ordinary commands independent. Online-only help cannot serve disconnected
users. Generated signatures plus curated examples avoid parallel API lists.

## Decisions

- Sigil gets docstrings, and the prose of a symbol comes from them.
- The first version covers every public signature, the eight guides and the most frequent error codes. Other codes print their registered message.

## Decisions for review

| Question | Recommendation and trade-off | Decision or evidence still needed |
| --- | --- | --- |
| Docstring form? | A first statement in `'...'` or `'''...'''`, as above. The other choice is a comment before the declaration, which needs no new literal. | Confirm the syntax. |
| Methods without a body? | A protocol or abstract requirement has no body to hold a docstring. In the first version, describe it in the docstring of its protocol or class. | Confirm, or define a place for it. |

## Validation

Install in a directory with spaces, disable network and remove Python from
PATH. Compare text and JSON across working directories and supported
targets. Check every public ID against exports, every code against the
registry and every documented snippet against its expected outcome.
Try ambiguous names, Unicode, empty queries, unknown codes, truncated
files, stale versions, optional dependencies missing and a local file
shadowing the catalog. Verify unrelated commands still work.

## Not included

No browser server, remote search, executable plugins, automatic package
installation, interactive REPL or generation of a project's public site.

## Delivery and references

Deliver docstrings first, with the change of `src/parser/sigil.ebnf`, and
write those of the standard library. Then the catalog builder and release checks, then the three command
families and shell-independent examples. See [diagnostics](034-structured-diagnostics.md),
[the CLI](../lang/tools/README.md) and [distribution](099-self-hosted-toolchain.md).

## Revision history

### Update — 2027-01-02

Review before approval. Said where each part of an entry comes from, took examples from `docs/examples` and put the release scripts in the first milestone. Kept the design references on Sigil specifications. Compatibility: none, the proposal is not implemented.

Recorded the answers under Decisions. Added docstrings and the multiline literal, which the proposal needs as the source of the prose: new syntax, with no change of meaning for a program accepted today. The status stays proposed.
