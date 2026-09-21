# Proposals

This directory holds language design proposals that do not yet have a
home in [`docs/lang/`](../lang/README.md). Every accepted proposal
moves into `docs/lang/<difficulty>/` keeping its assigned `sep` ID and
filename prefix. The 3-digit prefix is globally unique and never
changes after assignment.

## Status vocabulary

| Status | Meaning |
|---|---|
| `proposed` | Submitted; under review. No commitment to implement. |
| `accepted` | Design frozen; implementation in progress. |
| `partial` | Some pipeline stages work; the rest are tracked in the page body. |
| `implemented` | Lexer, parser, analyzer, codegen, and runtime are all in place. |
| `reserved` | Vocabulary exists; parser refuses the feature. |
| `rejected` | Evaluated and intentionally not pursued. |
| `superseded` | Replaced by another SEP. |

## Frontmatter schema

```yaml
---
sep: 028
status: proposed
proposed: 2026-09-21
approved:
implemented:
superseded-by:
---
```

- `sep`: 3-digit global ID. Reserved range `001`-`027` belongs to the
  existing feature pages; new proposals start at `028`.
- `status`: one of the values above.
- `proposed`: ISO date the proposal first landed in the repo.
- `approved`: ISO date the design was accepted (set when status moves
  to `accepted`, `partial`, or `implemented`).
- `implemented`: ISO date the feature reached end-to-end coverage
  (set when status moves to `implemented`).
- `superseded-by`: ID of the replacement SEP, when applicable.

The page title is the H1; do not duplicate it in frontmatter.

## Lifecycle

1. Copy [`TEMPLATE.md`](./TEMPLATE.md). Assign the next free `sep` ID.
2. Set `status: proposed` and `proposed:` to today.
3. Open a PR. Discuss in review.
4. On accept: set `status: accepted`, fill `approved:`, move the file
   to `docs/lang/<difficulty>/`. Keep `sep` and the filename prefix
   unchanged.
5. As pipeline stages come online, bump `status: partial` then
   `implemented` and fill `implemented:`.

## See also

- [SEP index](../SEP-INDEX.md)
- [Language reference](../lang/README.md)
