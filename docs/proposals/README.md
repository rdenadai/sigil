# Sigil Enhancement Proposals

This directory is the single home for every SEP, from `001` onward. It contains
implemented, partial, accepted, proposed, reserved, rejected, and superseded
language designs. SEP IDs are global and stable; they do not depend on the
directory layout or the user-guide reading order.

The user-facing documentation is [`docs/lang/`](../lang/README.md). A proposal
may define behavior before implementation, but that behavior must not be
presented as available language in the user guide until its full compiler
pipeline works.

## Status Vocabulary

| Status | Meaning |
|---|---|
| `proposed` | Submitted; under review. No commitment to implement. |
| `accepted` | Design frozen; implementation in progress. |
| `partial` | Some pipeline stages work; the rest are tracked in the page body. |
| `implemented` | Lexer, parser, analyzer, codegen, and runtime are all in place. |
| `reserved` | Vocabulary exists; parser refuses the feature. |
| `rejected` | Evaluated and intentionally not pursued. |
| `superseded` | Replaced by another SEP. |

## Frontmatter Schema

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

- `sep`: 3-digit global ID, never reused.
- `status`: one of the values above.
- `proposed`: ISO date the proposal first landed in the repository.
- `approved`: ISO date the design was accepted.
- `implemented`: ISO date the feature reached end-to-end coverage.
- `superseded-by`: replacement SEP ID, when applicable.

The page title is the H1; do not duplicate it in frontmatter.

## Lifecycle

1. Copy [`TEMPLATE.md`](./TEMPLATE.md) and assign the next free global ID.
2. Set `status: proposed` and `proposed:` to today.
3. Discuss the design in a pull request.
4. When implementation starts, set `approved:` and use `accepted` or `partial`.
5. When every compiler stage works, set `status: implemented` and `implemented:`.
6. Add or update the entry in [`SEP-INDEX.md`](../SEP-INDEX.md).

Proposal examples illustrate contracts and may be non-runnable. Runnable user
examples belong in `docs/examples/` and are covered by
`tests/test_examples.py`, including explicit strict xfails while features are
unfinished.

## See Also

- [SEP index](../SEP-INDEX.md)
- [Language guide](../lang/README.md)
