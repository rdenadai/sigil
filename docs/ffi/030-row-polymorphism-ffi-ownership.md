# SEP 030 FFI Ownership Appendix

This appendix is normative for [the SEP 030 C ABI companion](030-row-polymorphism-ffi.md).

## Failure and Ownership Rules

Resource limits reject bounded-but-too-large requests before allocation. Every
ABI-managed allocation reserves against `max_total_bytes`; allocator failure or
budget exhaustion returns `SIGIL_RESOURCE_LIMIT` and does not abort the host.
Validation and limit failures are recoverable. No exception, panic, or
untranslated unwind crosses the C boundary. Failed operations release every
partially acquired managed value and return no owned partial output.

Every retain operation, including category-specific retains and `value_retain`,
checks reference-count saturation and the live-byte/handle budgets before
incrementing. Saturation or budget exhaustion returns `SIGIL_RESOURCE_LIMIT`
without changing the reference count or ownership. Release operations remain
valid after a failed retain.

## Acceptance Requirements

Generated headers must compile after `<complex.h>` and when two different module
headers are included together. Future integration tests must cover negotiation,
table-size gating, module pinning, descriptor compatibility, cross-category
tokens, primitive validation, output reuse, iterator end/errors, and
parent-builder release before descendant finish. Future ABI acceptance tests
must cover all iterator-output aliases, unchanged outputs after rejection,
allocator-failure `SIGIL_RESOURCE_LIMIT` returns, cleanup of partially acquired
values, and distinct modules generated against different minor versions included
in both orders against the same `sigil_runtime_abi_v1.h`. They must also cover
newer-module to older-runtime negotiation rejection before any unavailable
callback is called.
