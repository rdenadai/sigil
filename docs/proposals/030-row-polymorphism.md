---
sep: 030
status: proposed
proposed: 2026-09-21
approved:
implemented:
superseded-by:
---
# Row Polymorphism

> **Status:** proposed

## Motivation

Records are nominal immutable values, while many functions only need a small
set of named fields. Protocols solve structural behavior and dynamic dispatch,
but a protocol is the wrong tool for data projection without methods, witness
tables, or class conformance.

Row types provide statically checked structural views over nominal records. A
function can state which fields it needs, preserve or ignore additional fields,
and remain independent of the record's declaration name.

Concrete layouts are an optimization for direct calls with known record types.
Row-typed storage and dynamic boundaries use erased reference-counted values.
The complete public C ABI is specified in the [SEP 030 FFI companion](../ffi/030-row-polymorphism-ffi.md).

## Syntax

Rows are type annotations. They are not value constructors and do not replace
nominal record declarations or record construction.

```sigil
record Person:
    name: string
    age: int32

fn greet(person: { name: string, ... }) -> string:
    return `Hello {person.name}`

fn main() -> None:
    let person: Person = Person { name: 'Ana', age: 30 }
    print(greet(person))
```

The row forms are:

```text
{ field: Type, ... }       open row: requires fields and permits extras
{ field: Type }            closed row: requires exactly these fields
{ field: Type, ...R }      open row with a row-tail type parameter
```

Fields may have a trailing comma. Labels must be unique. The ellipsis must be
last. Rows are valid in parameter, return, local, field, collection, option,
tuple, array, and callable type annotations. They are not valid as class or
protocol bases.

### Named row tails

`R: row` declares a row-tail type parameter. It is not a protocol bound and
does not provide protocol member lookup.

```sigil
record User:
    name: string
    email: string

fn preserve_name[R: row](value: { name: string, ...R }) -> { name: string, ...R }:
    return value

fn main() -> None:
    let user: User = User {
        name: 'Ana',
        email: 'ana@example.com',
    }
    let same: { name: string, ... } = preserve_name(user)
    print(same.name)
```

The return type preserves the caller's complete row shape. `Person { field: value }`
is the record construction syntax; `Person(name=value)` is not Sigil syntax.

### Callable rows

Callable row compatibility is invariant. A callable accepting one row shape is
not silently substituted for a callable accepting a narrower or wider shape.

```sigil
record Person:
    name: string
    age: int32

fn display(value: { name: string, ... }) -> string:
    return value.name

fn main() -> None:
    let render: Callable[{ name: string, ... }, string] = display
    let person: Person = Person { name: 'Ana', age: 30 }
    print(render(person))
```

## Semantics

### Structural sources

In Sigil source code, nominal records are the only structural sources for a
row. Existing row-typed values are reusable views of those record sources when
their descriptors are compatible. Classes, protocol values, tuples, maps, and
arbitrary objects do not satisfy rows merely because they expose a matching
member.

At the public C ABI boundary, a validated descriptor-bound row handle is also a
valid source for an exported row parameter. See the FFI companion for handle
authentication, schema descriptors, and builder rules.

Records remain nominal for declaration, construction, and assignment. Row
compatibility is a checked view, not inheritance or implicit record conversion.
Row views are immutable; assigning through a row view is rejected.

### Closed and open rows

A closed row requires an exact label set:

```sigil
record NameOnly:
    name: string

record Person:
    name: string
    age: int32

fn exact(value: { name: string }) -> string:
    return value.name

fn main() -> None:
    let name_only: NameOnly = NameOnly { name: 'Ana' }
    print(exact(name_only))

    # Rejected: Person has extra field `age`.
    # exact(Person { name: 'Bia', age: 30 })
```

An open row requires its listed labels and permits additional labels:

```sigil
fn open(value: { name: string, ... }) -> string:
    return value.name

fn main() -> None:
    let person: Person = Person { name: 'Bia', age: 30 }
    print(open(person))
```

Field types use ordinary Sigil type compatibility. A missing field, mismatched
field type, duplicate label, or forbidden extra field is an analyzer error.
Defaulted record fields are part of the record shape even when construction
omits them.

### Tails and inference

For `{ name: string, ...R }`, inference binds `R` to source fields not listed
explicitly. A row-tail type parameter cannot contain a field already listed in
the same row. The analyzer records lacks-label constraints while unifying tails.

Row type equality is canonical: field order in annotations does not affect the
type. Canonical order is used for unification, specialization, mangling, and
cache keys. Recursive row tails and recursive record layouts are rejected.
Unresolved row-tail parameters are rejected before native lowering.

### Storage and representation

Every row-typed storage location uses an erased row handle. This includes row
locals that escape a direct call, record fields, returns without a concrete
caller shape, collection elements, arrays, tuples, options, branch joins, and
dynamic callable values. The handle owns field storage and a private descriptor.

The analyzer annotates each row expression and storage edge with one of:

- `DirectLayout(record identity)` for a transient direct call with a known
  nominal layout;
- `ErasedHandle(descriptor)` for storage, aggregate insertion, assignment,
  return, branch joins, dynamic calls, and budget fallback.

Codegen consumes these annotations and inserts conversions only at annotated
boundaries. An erased input always selects erased dispatch; it is never
reinterpreted as a native record layout.

### Generic specialization

Generic functions and non-generic open-row functions may specialize known direct
calls. Semantic row identity contains canonical fields and row-tail substitution.
Codegen adds nominal record identity, generic arguments, and physical layout to
the direct-layout variant key.

Each source function has a budget of 32 complete direct-layout variant keys. A
variant includes every row argument and return layout. Reachable keys are sorted
by canonical serialized key; the first 32 receive direct implementations and
later keys use erased dispatch. Clean and incremental builds use the same order.
Fallback is verbose diagnostic information, not a type error.

```sigil
record Person:
    name: string
    age: int32

record Account:
    name: string
    balance: int64

fn name_of(value: { name: string, ... }) -> string:
    return value.name

fn main() -> None:
    let person: Person = Person { name: 'Ana', age: 30 }
    let account: Account = Account { name: 'Bia', balance: 100 }
    print(name_of(person))
    print(name_of(account))
```

### Equality, hashing, and ownership

Floating equality uses canonical numeric values: all NaN values compare equal
and hash identically, and positive and negative zero compare equal and hash
identically. Complex equality and hashing apply those same rules independently
to the real and imaginary components. These rules apply recursively to rows,
tuples, options, and collections.

Row and FFI collection representations are immutable snapshots; this does not
supersede SEP 009's mutable language collection rules. Mutable language
collections are never hashable and cannot be used in hash-required positions.
An immutable snapshot array, list, or tuple is hashable when every element is
hashable; a set when every element is hashable; and a map when every key and
value is hashable. Construction does not require the snapshot itself to be
hashable: unhashable map values prevent hash-required use of that snapshot.
Collection hashes use canonical element order: sequence order for
arrays/lists/tuples, sorted element hashes for sets, and sorted key/value hash
pairs for maps.

Row equality compares the complete underlying shape and all fields, not only
labels visible through the current annotation. Equal visible fields with
different hidden fields are not equal. Hashing follows the same rule and is
available only when every field is hashable.

Every erased row carries either a compiler-generated private descriptor for its
nominal record layout or a canonical ABI schema descriptor. Descriptors declared
compatible belong to one equality/hash equivalence class. Rows compare equal
only within the same class and when all complete fields compare equal. Hashes
include equivalence-class identity; ordinary finite hash collisions are valid.

Concrete and erased representations have identical recoverable behavior and
equality/hash results inside Sigil. The C FFI may expose a retained public
projection as a boundary wrapper; its projection-only equality/hash behavior
and its rejection of incomplete projected keys are defined by the companion
ABI, not by core row equality. Erased fallback may allocate. During exported
FFI dispatch, allocation failure is recoverable as `SIGIL_RESOURCE_LIMIT` and
does not terminate the host; process-level OOM policy applies only to non-FFI
execution.

Erased rows retain or freeze nested managed values using record and collection
ownership rules. Conversion failure releases every acquired field. Private
descriptors are runtime-owned and do not depend on public module loading.

### Supported values

Rows may contain values supported by immutable record storage: primitive types,
strings, records, tuples, options, arrays, lists, sets, and maps when nested
ownership requirements hold. `None` denotes only the absence case of
`Option[T]`, represented by the option constructor rather than a standalone
row or collection value. `Result` and union fields remain deferred until their
value ABIs are defined. Classes, protocol values, closures,
functions, `Ellipsis`, `Object`, `Callable`, and recursive record values are
rejected at the public FFI boundary with `row_ffi_unsupported_field`.

## Public FFI Boundary

`export fn` marks a function for the public C ABI. The syntax is proposed here;
it is currently reserved by the grammar but not dispatched by the parser.

```sigil
record Person:
    name: string
    age: int32

export fn greeting(person: { name: string, ... }) -> string:
    return `Hello {person.name}`
```

The FFI companion defines shared-library artifacts, negotiated runtime and
module tables, authenticated handles, public row-schema descriptors, immutable
builders, primitive/nested value accessors, module lifetime, and C acceptance
tests. Exported calls always use erased dispatch. No native record layout is
public ABI.

## Diagnostics

Stable analyzer diagnostics include:

- `row_duplicate_field`
- `row_tail_not_last`
- `row_tail_duplicate_field`
- `row_closed_extra_field`
- `row_missing_field`
- `row_field_type_mismatch`
- `row_invalid_source`
- `row_unresolved_tail`
- `row_specialization_fallback`
- `row_ffi_unsupported_field`
- `row_builder_descriptor_mismatch`

Diagnostics identify the row annotation and, where applicable, the source field
causing the mismatch. Runtime C validation returns `sigil_status` values.

## Alternatives considered

- Protocols for every field projection: rejected because protocols imply
  conformance, witnesses, and dynamic dispatch, while rows describe data shape.
- Structural compatibility for classes, tuples, and maps: rejected because it
  overlaps with protocols and makes field ownership ambiguous.
- Always erasing rows: rejected because known direct calls would pay for
  allocation and indirection unnecessarily.
- Exposing native record structs through C: rejected because layout changes
  would become ABI breaks.
- Unbounded specialization: rejected because shape growth inflates compile and
  link cost; the 32-key budget gives a deterministic erased fallback.

## Acceptance tests

Implementation is incomplete until tests cover:

- Closed/open/tail parser and analyzer fixtures, including invalid sources,
  missing fields, extra fields, duplicate labels, writes, unresolved tails,
  recursion, and generic substitution.
- Thirty-two canonical direct variants and deterministic erased fallback at the
  33rd variant, including distinct physical layouts with equal visible fields.
- Concrete and erased projection, equality, hashing, and nested ownership.
- ABI negotiation, table-size gating, major/minor compatibility, two module
  headers in one C translation unit, collision-safe names, module pinning, and
  authenticated cross-category token rejection.
- Descriptor-bound builders, parent release before descendant finish, duplicate
  setters, every supported primitive/nested constructor, and closed/open schema
  validation.
- Traversal bounds, missing keys, scalar output states, empty output reuse,
  iterator end/error behavior, set/map output placement, and child lifetimes.

## Status

Proposed. SEP 030 defines row language semantics and the erased runtime model.
Its public ABI companion defines the C boundary. No row syntax, row analyzer,
erased runtime, export dispatcher, or public ABI is implemented yet.

## Implementation phases

1. Parse closed/open rows and report diagnostics.
2. Add record projection, row-tail inference, canonicalization, and layout-aware
   specialization.
3. Add erased storage boundaries, ownership, equality, hashing, and deterministic
   fallback.
4. Implement the FFI companion's negotiated runtime/module ABI, builders,
   descriptors, traversal, and module lifetime.
5. Add runnable examples, C integration tests, documentation, and promotion gates.

## See also

- [Row FFI ABI companion](../ffi/030-row-polymorphism-ffi.md)
- [Records](016-records.md)
- [Protocols](017-protocols.md)
- [Generics](021-generics.md)
- [Collections](009-collections.md)
- [Modules and Imports](013-modules.md)
- [Result and Try](018-result-and-try.md)
- [Language guide](../lang/README.md)
- [SEP index](README.md#sep-index)
