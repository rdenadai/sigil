# SEP 030 Companion: Row FFI ABI

This document is the normative C ABI companion to [SEP 030: Row
Polymorphism](../proposals/030-row-polymorphism.md). It defines the public ABI for
`export fn` row parameters and returns. The language semantics remain in SEP
030.

## Artifact and Discovery

`--emit-c-abi` produces `lib<encoded-module-path>_abi_v<major>_m<minor>.so` and
`<encoded-module-path>_abi_v<major>_m<minor>.h`; the runtime SDK supplies and
installs canonical `sigil_runtime_abi_v1.h` once. Modules link against
`libsigil_runtime_abi_v1.so.1`, never embed a private runtime, and initially
support Linux x86-64/GCC-compatible C ABI/ELF visibility. Other platforms require
an explicit ABI extension. Each output directory has one recorded module source
identity and ABI version; mismatches refuse overwrite, so separate builds need
separate directories or content-addressed suffixes.

Only runtime and module negotiation symbols are directly exported. Runtime
operations and generated exports are function pointers in negotiated tables.
Internal symbols use hidden visibility.

The SDK emits one guarded canonical header per ABI major, beginning with
`sigil_runtime_abi_v1.h`, containing fixed-width types, negotiation declarations,
and that major's superset runtime table. Minor additions are append-only and
table-size gated. Module headers include the canonical header and define only
ABI-major-qualified module declarations using the same reversible full-path
encoding for libraries, headers, guards, and symbols. Multiple distinct modules
may share a translation unit; only one generated version per module path and one
ABI major per translation unit/process are allowed. Cross-major use needs separate
processes or an explicit ABI bridge.

The shared public header includes `<stddef.h>` and `<stdint.h>`. Handles are
authenticated, non-reused `uint64_t` capabilities:

```c
#define SIGIL_INVALID_HANDLE UINT64_C(0)
#define SIGIL_ABI_VERSION_MAJOR UINT32_C(1)
#define SIGIL_ABI_VERSION_MINOR UINT32_C(0)

typedef uint64_t sigil_row_handle;
typedef uint64_t sigil_string_handle;
typedef uint64_t sigil_option_handle;
typedef uint64_t sigil_tuple_handle;
typedef uint64_t sigil_array_handle;
typedef uint64_t sigil_list_handle;
typedef uint64_t sigil_set_handle;
typedef uint64_t sigil_map_handle;
typedef uint64_t sigil_iterator_handle;
typedef uint64_t sigil_module_handle;
typedef uint64_t sigil_row_schema_handle;
typedef uint64_t sigil_schema_identity;

typedef struct {
    const uint8_t *data;
    size_t len;
} sigil_string_view;

typedef uint32_t sigil_schema_field_kind;
#define SIGIL_SCHEMA_BOOL UINT32_C(0)
#define SIGIL_SCHEMA_BYTE UINT32_C(1)
#define SIGIL_SCHEMA_CHAR UINT32_C(2)
#define SIGIL_SCHEMA_I8 UINT32_C(3)
#define SIGIL_SCHEMA_I32 UINT32_C(4)
#define SIGIL_SCHEMA_I64 UINT32_C(5)
#define SIGIL_SCHEMA_F32 UINT32_C(6)
#define SIGIL_SCHEMA_F64 UINT32_C(7)
#define SIGIL_SCHEMA_COMPLEX UINT32_C(8)
#define SIGIL_SCHEMA_STRING UINT32_C(9)
#define SIGIL_SCHEMA_ROW UINT32_C(10)
#define SIGIL_SCHEMA_OPTION UINT32_C(11)
#define SIGIL_SCHEMA_TUPLE UINT32_C(12)
#define SIGIL_SCHEMA_ARRAY UINT32_C(13)
#define SIGIL_SCHEMA_LIST UINT32_C(14)
#define SIGIL_SCHEMA_SET UINT32_C(15)
#define SIGIL_SCHEMA_MAP UINT32_C(16)
```

Each runtime derives a per-process secret and authenticates every token. Handle
registry validation, temporary acquisition, reference-count changes, final
release, and registry removal are atomic with respect to concurrent threads.
An operation acquires a temporary borrow before dereferencing a live handle;
final destruction waits for active borrows to finish. Concurrent use is safe
only when each caller owns or acquires a valid reference. `iterator_next` is
linearizable per iterator handle: cursor advancement, end state, and error state
are one atomic operation. Concurrent callers with valid references therefore
observe each source entry at most once and cannot skip entries due to cursor
races. Tokens
contain a monotonically increasing per-runtime identifier and are never issued
again; exhaustion returns `SIGIL_RESOURCE_LIMIT`. Registry entries record the
issuing runtime, module-table identity, and handle kind for each live token;
released entries are removed,
so registry memory is bounded by `max_live_handles`. Every operation validates
authentication, runtime, liveness, and expected kind before dereference.
Guessable, modified, foreign, stale, released, or cross-category tokens return
`SIGIL_INVALID_ARGUMENT`.

## Status and Negotiation

```c
typedef uint32_t sigil_status;
#define SIGIL_OK UINT32_C(0)
#define SIGIL_MISSING_FIELD UINT32_C(1)
#define SIGIL_TYPE_MISMATCH UINT32_C(2)
#define SIGIL_ABI_MISMATCH UINT32_C(3)
#define SIGIL_INVALID_ARGUMENT UINT32_C(4)
#define SIGIL_DUPLICATE_FIELD UINT32_C(5)
#define SIGIL_OUT_OF_BOUNDS UINT32_C(6)
#define SIGIL_KEY_NOT_FOUND UINT32_C(7)
#define SIGIL_RESOURCE_LIMIT UINT32_C(8)
#define SIGIL_OPTION_EMPTY UINT32_C(9)

typedef struct {
    size_t max_input_bytes;
    size_t max_total_bytes;
    size_t max_collection_elements;
    size_t max_nesting_depth;
    size_t max_builder_fields;
    size_t max_builder_descendants;
    size_t max_live_handles;
} sigil_resource_limits;

typedef struct {
    uint32_t major;
    uint32_t minor;
} sigil_abi_version;

typedef struct sigil_runtime_context sigil_runtime_context;
typedef struct sigil_runtime_api sigil_runtime_api;

sigil_status sigil_runtime_abi_v1_negotiate(
    sigil_abi_version requested,
    const sigil_runtime_context **context,
    const sigil_runtime_api **out
);

```

The shared header contains only module-independent declarations. Each generated
module header adds its own encoded table typedef and negotiation declaration:

```c
typedef struct sigil_3_app_abi_v1_module_api sigil_3_app_abi_v1_module_api;

#define SIGIL_3_APP_MODULE_VERSION_MAJOR UINT32_C(1)
#define SIGIL_3_APP_MODULE_VERSION_MINOR UINT32_C(0)
#define SIGIL_3_APP_RUNTIME_ABI_MAJOR UINT32_C(1)
#define SIGIL_3_APP_RUNTIME_ABI_MINOR UINT32_C(0)

sigil_status sigil_3_app_abi_v1_module_negotiate(
    const sigil_runtime_context *context,
    sigil_abi_version requested,
    sigil_module_handle *module,
    const sigil_3_app_abi_v1_module_api **out
);
```

The module symbol and table type use the encoded module path and ABI major. For
module `app` at ABI major 1 the names are
`sigil_3_app_abi_v1_module_negotiate` and
`sigil_3_app_abi_v1_module_api`; another module or major uses its own encoded
names.
The loader resolves the negotiation symbol with `dlsym` on the specific
`dlopen` handle for the selected artifact using local symbol visibility; it never
uses process-global lookup. Multiple builds of one module identity must use
distinct minor-qualified artifacts and explicit handle-local resolution.

Module names use reversible length-prefixed encoding. Each UTF-8 path component
first escapes `_` and non-identifier bytes as `_xx`, then uses
`<encoded-byte-length>_<encoded-bytes>`. Components are joined with `_` and
prefixed by `sigil_`. The same encoder applies to source identifiers in
discovery symbols, table types, descriptors, constructors, accessors, and
members. Direct symbols include the encoded module path. Table member names are
scoped by their module-qualified table type. Encoding collisions are compiler
errors.

The runtime negotiation symbol is ABI-major-qualified; major 1 exports
`sigil_runtime_abi_v1_negotiate`, and each later major uses its own symbol and
soname. The caller obtains the runtime context and table first, then passes the opaque
context to the module discovery function. The module compares the context token
against the live contexts issued by its linked runtime singleton before reading
any context state. Null, forged, stale, and cross-runtime contexts return
`SIGIL_INVALID_ARGUMENT` without dereference. The requested module major must
match the module's supported major, and a requested module minor greater than
the module's supported minor is rejected. The generated module header exposes
module version and minimum runtime requirements through the four constants
shown above (with the encoded module name substituted). The caller requests the
minimum module minor supported by both host and module before module negotiation.
The module separately compares its required runtime major/minor with the linked
runtime context and `sigil_runtime_api.size`; insufficient runtime support
returns `SIGIL_ABI_MISMATCH` before exposing a module table. Module contract versioning
is independent of runtime ABI versioning: export/schema changes do
not require a runtime ABI bump when runtime callbacks and representations are
unchanged.
Each table contains `size` and negotiated `version`; callers access only fields
within `size`. Tables evolve append-only within a major version: existing field
offsets, C types, calling conventions, and semantics never change.
Any change to an existing export's parameter/return types, row openness, required
labels, field types, managed schema, or compatibility behavior requires a module
ABI major-version bump and a new generated module symbol/header constant. A
minor-version bump may only append new export members or schema accessors without
changing existing members. Clients negotiate module version separately from the
runtime ABI before using any generated export table.

Negotiation validates output-pointer arguments before use. Null output pointers
return `SIGIL_INVALID_ARGUMENT`. Valid context/table pointers are initialized
to `NULL`, and the module handle is initialized to `SIGIL_INVALID_HANDLE`,
before validation; failure leaves those sentinels unchanged.

Module negotiation returns an owned module handle and pins its shared library.
The module table contains `module_retain` and `module_release`. Generated
modules are never unloaded with `dlclose` during process lifetime. This keeps
copied table and export pointers, descriptors, builders, iterators, and managed
values valid after their module handles are released. `module_release` only
releases the caller's lease; process shutdown owns final library teardown.
Module handles are scoped to the generated module table that issued them.
`module_retain` and `module_release` reject a live handle issued by another
module table or runtime with `SIGIL_INVALID_ARGUMENT` before changing ownership.

The negotiated runtime context and runtime table are process-lifetime objects;
there is no runtime shutdown or unload operation before process exit. Runtime
teardown occurs only after all module, schema, builder, iterator, and value
cleanup.

Each runtime context has fixed resource limits returned by `limits_get`. Every
size-bearing operation enforces these limits before allocation or traversal:
input bytes, total live managed bytes, label bytes, collection elements/pairs,
nesting depth, builder fields and descendants, iterator state, and live handles.
Exceeding a limit returns `SIGIL_RESOURCE_LIMIT` and leaves outputs at their
failure sentinels. Limits are cumulative for persistent builder descendants and
live handles; callers cannot raise them through this ABI.

All public by-value structs in ABI major version 1, including
`sigil_string_view`, `sigil_value`, `sigil_map_pair`, `sigil_resource_limits`,
and `sigil_abi_version`, are layout-frozen. Their size, alignment, field order,
and field meaning cannot change within major version 1. A layout change or an
extension requiring new fields requires a new ABI major version and negotiated
header. This prevents `limits_get` or any value-array operation from writing
beyond a caller's older struct layout.

## Runtime API Table

The complete table is declared after all public value and handle types below.
Its order is normative and new minor-version members are appended only at the
end. Every output pointer is required to be non-null unless its signature
explicitly documents a nullable output. Scalar outputs are
initialized to zero before work and remain zero on failure. Handle outputs are
initialized to `SIGIL_INVALID_HANDLE`. `sigil_value` outputs must already have
tag `SIGIL_VALUE_NONE`; nonempty outputs return `SIGIL_INVALID_ARGUMENT`
unchanged. `iterator_next` set iterators require non-null `has_value` and
`out_key`, `out_key` must already have tag `SIGIL_VALUE_NONE`, and `out_value`
must be `NULL`. No output pointer may overlap any pointer-based input object or
input-backed storage, including partial overlap; such overlap returns
`SIGIL_INVALID_ARGUMENT` before output initialization; this pre-initialization
alias rejection is an explicit exception to the failure-sentinel rule. For
by-value inputs, the
caller must not alias output storage because the callee cannot observe the
caller's input address; this is a caller precondition, not a runtime-detectable
rejection. Output pointers within one call must also be mutually
non-overlapping, including partial overlap; aliases return
`SIGIL_INVALID_ARGUMENT` before any output initialization.
Every table `size` is a byte extent from the start of that table through the
last available member. A member may be read or called only when
`offsetof(struct table_type, member) +
sizeof(((struct table_type *)0)->member) <= table->size`; otherwise it is
unavailable. Generated module tables use their concrete struct type in the same
expression. Negotiated minor versions define the minimum required byte
extent, and callers must reject a table with a smaller extent before using that
minor's members. This rule applies to runtime and module tables.

## Export Table

An exported `fn greeting` becomes `export_8_greeting` in the generated module
table. The table is module-qualified, so two modules can safely be included in
one C translation unit:

```c
struct sigil_3_app_abi_v1_module_api {
    size_t size;
    sigil_abi_version version;
    sigil_status (*module_retain)(sigil_module_handle);
    sigil_status (*module_release)(sigil_module_handle);
    sigil_status (*schema_8_greeting_param_0)(sigil_row_schema_handle *);
    sigil_status (*schema_8_greeting_return)(sigil_row_schema_handle *);
    sigil_status (*schema_9_normalize_param_0)(sigil_row_schema_handle *);
    sigil_status (*schema_9_normalize_return)(sigil_row_schema_handle *);
    sigil_status (*schema_child)(
        sigil_row_schema_handle,
        sigil_string_view,
        sigil_row_schema_handle *
    );
    sigil_status (*schema_kind)(sigil_row_schema_handle, sigil_schema_field_kind *);
    sigil_status (*schema_tuple_arity)(sigil_row_schema_handle, size_t *);
    sigil_status (*schema_tuple_is_variadic)(sigil_row_schema_handle, uint8_t *);
    sigil_status (*schema_tuple_element)(sigil_row_schema_handle, sigil_row_schema_handle *);
    sigil_status (*schema_array_length)(sigil_row_schema_handle, size_t *);
    sigil_status (*schema_field_schema)(sigil_row_schema_handle, size_t, sigil_row_schema_handle *);
    sigil_status (*schema_option_payload)(sigil_row_schema_handle, sigil_row_schema_handle *);
    sigil_status (*schema_tuple_member)(sigil_row_schema_handle, size_t, sigil_row_schema_handle *);
    sigil_status (*schema_collection_element)(sigil_row_schema_handle, sigil_row_schema_handle *);
    sigil_status (*schema_map_key)(sigil_row_schema_handle, sigil_row_schema_handle *);
    sigil_status (*schema_map_value)(sigil_row_schema_handle, sigil_row_schema_handle *);
    sigil_status (*schema_field_count)(sigil_row_schema_handle, size_t *);
    sigil_status (*schema_field_label)(sigil_row_schema_handle, size_t, sigil_string_view *);
    sigil_status (*schema_field_kind)(sigil_row_schema_handle, size_t, sigil_schema_field_kind *);
    sigil_status (*schema_field_required)(sigil_row_schema_handle, size_t, uint8_t *);
    sigil_status (*schema_is_open)(sigil_row_schema_handle, uint8_t *);
    sigil_status (*schema_identity)(sigil_row_schema_handle, sigil_schema_identity *);
    sigil_status (*schema_retain)(sigil_row_schema_handle);
    sigil_status (*schema_release)(sigil_row_schema_handle);
    sigil_status (*export_8_greeting)(sigil_row_handle, sigil_string_handle *);
    sigil_status (*export_9_normalize)(sigil_row_handle, sigil_row_handle *);
};
```

An exported C call always enters erased dispatch. It never reinterprets an
erased handle as a native record layout. Direct-layout specialization is an
internal optimization for statically known Sigil calls.

### Export signature mapping

Generated export members preserve source parameter order. Scalar parameters use
their fixed-width C representations. `string`, row, option, tuple, array, list,
set, and map parameters use their authenticated handle types. Every exported
function returns `sigil_status`; its source return value becomes the final
non-null output pointer. `None` returns no output pointer. Managed outputs are
new owned handles initialized to `SIGIL_INVALID_HANDLE` on entry and released
through the runtime table. Every exported managed parameter and return position,
including top-level options and collections, gets a generated schema accessor
returning its complete owned schema descriptor. Nested schema access starts from
that accessor and uses the same recursive child APIs as row fields.

The scalar mapping is normative:

| Sigil type | C type |
|---|---|
| `bool` | `uint8_t` containing `0` or `1` |
| `byte` | `uint8_t` |
| `char` | `uint32_t` Unicode scalar |
| `int8` | `int8_t` |
| `int32` | `int32_t` |
| `int64` | `int64_t` |
| `float32` | `float` |
| `float64` | `double` |
| `complex` | `sigil_complex` |
| `string` | `sigil_string_handle` |
| row/option/tuple/array/list/set/map | corresponding authenticated handle |
| `None` return | no output pointer |

Managed return handles are owned by the caller. Scalar return values are written
to their output pointer only after validation succeeds.

Bool parameters and outputs use `uint8_t`; every incoming bool must be exactly
`0` or `1`. Other values return `SIGIL_INVALID_ARGUMENT` before export
dispatch. Scalar outputs are zeroed on entry and remain zero on failure.

For example:

```sigil
export fn greeting(person: { name: string, ... }) -> string:
    return `Hello {person.name}`

export fn normalize(person: { name: string, ... }) -> { name: string, ... }:
    return person
```

generates module-table members equivalent to:

```c
sigil_status (*export_8_greeting)(
    sigil_row_handle person,
    sigil_string_handle *out
);
sigil_status (*export_9_normalize)(
    sigil_row_handle person,
    sigil_row_handle *out
);
```

The export wrapper validates every managed input handle, including option,
tuple, array, list, set, and map handles, against its complete generated schema
before entering erased dispatch. Multiple return and parameter types follow the
same positional rule and use the corresponding table handle or scalar type.

## Rows and Builders

Public row positions expose owned schema accessors even for private nominal
records; `schema_child` and all recursive accessors return owned descriptors that
retain the module. `schema_kind` selects accessors; `schema_field_schema` covers
every field kind; and option, tuple, collection, and map child accessors recurse.
Schema identities are exact-descriptor keys, unique within one runtime and never
reused, not compatibility tokens. Fixed tuples expose arity and members;
variadic tuples expose `schema_tuple_element`; fixed arrays expose
`schema_array_length`. Invalid kinds return `SIGIL_TYPE_MISMATCH`, and indexes
outside bounds return `SIGIL_OUT_OF_BOUNDS`. `schema_retain`/`schema_release`
control lifetime; labels are borrowed until schema release.
`schema_field_label` initializes `data` to `NULL` and `len` to `0` on entry and
on every failure. On success it returns a borrowed string view whose bytes
remain valid until the schema handle is released; callers must copy the label
before `schema_release`. Every schema returned by `schema_field_schema` or a
kind-specific child accessor is a new owned handle, retains the module, and
must be released with `schema_release`; the parent may be released immediately.

`schema_child` also returns a new owned schema handle, retains the module, and
must be released with `schema_release`; its parent may be released immediately.

```c
typedef uint64_t sigil_row_builder_handle;

sigil_status (*row_builder_new)(
    sigil_row_schema_handle,
    sigil_row_builder_handle *
);
sigil_status (*row_builder_set_i32)(
    sigil_row_builder_handle,
    sigil_string_view,
    int32_t,
    sigil_row_builder_handle *
);
sigil_status (*row_builder_finish)(
    sigil_row_builder_handle,
    sigil_row_handle *
);
sigil_status (*row_builder_release)(sigil_row_builder_handle);
```

`row_builder_new` accepts only a schema whose top-level kind is
`SIGIL_SCHEMA_ROW`; option, tuple, collection, map, and primitive schemas return
`SIGIL_TYPE_MISMATCH`.

Builders retain their bound schema and module pin until `row_builder_release`;
releasing the caller's schema handle cannot invalidate the builder or any
descendant. Builders are persistent. Setters return new builders and leave sources
unchanged. Before returning, a derived builder independently retains or freezes
every inherited managed field and every new managed input. Parent release cannot
invalidate descendants. Setting an existing label returns
`SIGIL_DUPLICATE_FIELD`, leaves the output as `SIGIL_INVALID_HANDLE`, and does
not retain or replace the new input. Because the input builder handle is passed
by value, callers must not alias its storage with the descendant output pointer;
this caller precondition is not runtime-detectable. Callers must use a distinct
temporary output, release the source builder after success, then replace their
current handle.

`finish` independently acquires ownership for every managed field, validates
the bound descriptor, required labels, types, and closed-row extras, then
produces an immutable row. An open-row export accepts any handle whose
descriptor satisfies its structural schema; it does not require exact nominal
descriptor identity. FFI builders may set only fields declared by their bound
schema. An open-row builder therefore creates the required-field projection
and cannot invent extra labels; extra fields can enter through a Sigil nominal
record or another prebuilt compatible descriptor.

`row_builder_finish` does not consume its builder. Repeated finish calls are
valid and return independent owned row handles; callers must release the builder
separately. On success and failure the builder remains valid until
`row_builder_release`.

An exported row handle carries the public schema view that admitted it. Row
getters and `row_get_value` reject labels not present in that public schema with
`SIGIL_MISSING_FIELD`, even when the private backing record contains the label.
This prevents an open-row return from exposing hidden private fields.
The row handle retains its public schema projection independently of the caller's
schema handle. Nested row handles returned by `row_get_value`, collection
traversal, or option access carry their own projected schema handles.

Inside Sigil, row equality and hashing use the complete backing descriptor and
fields. At the public FFI boundary, `row_equal` and `row_hash` use the retained
public projection descriptor and visible fields only. `set_contains` and
`map_get` reject any key whose type contains a projected row with hidden fields,
returning `SIGIL_TYPE_MISMATCH` before comparison. This rejection is recursive
through options, tuples, arrays, lists, sets, and maps, so composite keys cannot
bypass the hidden-field collision rule. Internal Sigil values retain their
 complete-shape semantics.

Iterator-returned projected keys are queried through the iterator that produced
them, which retains the source collection:

```c
sigil_status (*set_iterator_contains)(sigil_iterator_handle, const sigil_value *, uint8_t *);
sigil_status (*map_iterator_get)(sigil_iterator_handle, const sigil_value *, sigil_value *);
```

These operations use the source collection's complete backing key identity and
return `SIGIL_INVALID_ARGUMENT` when the iterator is not the matching set/map
iterator. They are the supported iterate-then-query path; ordinary
`set_contains` and `map_get` continue to reject projected composite keys.
Their output pointers must not overlap the input key object; overlapping storage
returns `SIGIL_INVALID_ARGUMENT` before any output write.
The set operation writes a zero/one result; the map operation writes a new owned
value and requires `out_value` to start as `SIGIL_VALUE_NONE`. The set output is
zeroed before validation; the map output remains `SIGIL_VALUE_NONE` and unchanged
on failure.
Float equality canonicalizes all NaN values as equal and canonicalizes positive
and negative zero as equal; their hashes use the same canonical forms. Complex
values apply those rules independently to real and imaginary components. The
same rules apply recursively to nested values.

`option_none` receives and stores the complete option schema, including its
payload type, and creates an owned typed empty option. `option_some` receives
the same schema, validates and retains a non-`SIGIL_VALUE_NONE` payload. Both constructors
initialize their output to `SIGIL_INVALID_HANDLE` before validation.

`map_from_pairs` takes a pointer to `sigil_map_pair` and a pair count, not an
element count. A zero count permits a null pair pointer and produces an empty
map. A nonzero count requires a non-null pointer; overflow in byte-size
calculation, invalid key/value tags, duplicate keys, or failed ownership checks
returns `SIGIL_INVALID_ARGUMENT` without producing a map.

Set elements and map keys must be recursively hashable under the core row
hashing rules. An unhashable set element or map key returns
`SIGIL_TYPE_MISMATCH` before allocation. Map values need not be hashable for map
construction or lookup; a map containing an unhashable value is itself
unhashable and cannot be nested in a hash-required position. This is a
construction rule, not a map-value restriction; it matches SEP 030's distinction
between collection construction and later hash-required use.

## Values and Traversal

```c
typedef struct {
    double real;
    double imaginary;
} sigil_complex;

typedef uint32_t sigil_value_tag;
#define SIGIL_VALUE_NONE UINT32_C(0)
#define SIGIL_VALUE_BOOL UINT32_C(1)
#define SIGIL_VALUE_BYTE UINT32_C(2)
#define SIGIL_VALUE_CHAR UINT32_C(3)
#define SIGIL_VALUE_I8 UINT32_C(4)
#define SIGIL_VALUE_I32 UINT32_C(5)
#define SIGIL_VALUE_I64 UINT32_C(6)
#define SIGIL_VALUE_F32 UINT32_C(7)
#define SIGIL_VALUE_F64 UINT32_C(8)
#define SIGIL_VALUE_COMPLEX UINT32_C(9)
#define SIGIL_VALUE_STRING UINT32_C(10)
#define SIGIL_VALUE_ROW UINT32_C(11)
#define SIGIL_VALUE_OPTION UINT32_C(12)
#define SIGIL_VALUE_TUPLE UINT32_C(13)
#define SIGIL_VALUE_ARRAY UINT32_C(14)
#define SIGIL_VALUE_LIST UINT32_C(15)
#define SIGIL_VALUE_SET UINT32_C(16)
#define SIGIL_VALUE_MAP UINT32_C(17)

typedef struct {
    sigil_value_tag tag;
    union {
        uint8_t boolean;
        uint8_t byte;
        uint32_t character;
        int8_t i8;
        int32_t i32;
        int64_t i64;
        float f32;
        double f64;
        sigil_complex complex_value;
        sigil_string_handle string;
        sigil_row_handle row;
        sigil_option_handle option;
        sigil_tuple_handle tuple;
        sigil_array_handle array;
        sigil_list_handle list;
        sigil_set_handle set;
        sigil_map_handle map;
    } payload;
} sigil_value;
```

Map construction consumes an array of explicit key/value pairs:

```c
typedef struct {
    sigil_value key;
    sigil_value value;
} sigil_map_pair;
```

The `complex_value` member is safe when consumers include `<complex.h>`. C
inputs validate boolean values (`0` or `1`) and Unicode scalar values for
`character` before lookup, equality, hashing, or insertion.

`SIGIL_VALUE_NONE` is reserved for an empty output sentinel. In the language,
`None` denotes absence of an `Option[T]`; it is not a standalone row,
collection, or payload value at this ABI boundary. `option_none` creates typed
absence, while `option_some` rejects a `SIGIL_VALUE_NONE` payload. There is no
standalone `None` schema or value tag.

Every `sigil_string_view` input validates UTF-8, rejects malformed sequences,
surrogates, and out-of-range scalar encodings before lookup or construction.
Every `sigil_value` input validates its tag range, primitive payload, and
tag-specific authenticated handle before any retain, release, comparison,
hash, insertion, or traversal. Invalid values return `SIGIL_INVALID_ARGUMENT`
without reading an incompatible union member. Every input pointer to
`sigil_value`, including pointers passed to retain, release, clear, builders,
options, sets, and maps, must be non-null; null returns
`SIGIL_INVALID_ARGUMENT` before dereference. Every `sigil_string_view` and
value-array API rejects null data when length/count is nonzero; null data is
permitted only for zero length/count. Size multiplication and pointer arithmetic
are checked before access.

Non-null input and output pointers must designate valid, correctly aligned,
readable or writable memory for the declared extent. The runtime can validate
nullness, lengths, overflow, and semantic contents; it cannot safely probe an
arbitrary non-null pointer. Passing an invalid non-null pointer is caller
undefined behavior.

`string_view` returns borrowed UTF-8 bytes. The data pointer and length remain
valid while the input string handle remains retained. C callers must copy bytes
they need after releasing that handle. On entry and on every failure,
`string_view` writes `*data = NULL` and `*len = 0`.

Traversal provides length/index for tuple, array, and list; membership for set;
lookup for map; presence/value for option; and explicit set/map iterators:

```c
sigil_status (*option_is_some)(sigil_option_handle, uint8_t *);
sigil_status (*option_get)(sigil_option_handle, sigil_value *);
sigil_status (*tuple_len)(sigil_tuple_handle, size_t *);
sigil_status (*tuple_get)(sigil_tuple_handle, size_t, sigil_value *);
sigil_status (*array_len)(sigil_array_handle, size_t *);
sigil_status (*array_get)(sigil_array_handle, size_t, sigil_value *);
sigil_status (*list_len)(sigil_list_handle, size_t *);
sigil_status (*list_get)(sigil_list_handle, size_t, sigil_value *);
sigil_status (*set_contains)(sigil_set_handle, const sigil_value *, uint8_t *);
sigil_status (*map_get)(sigil_map_handle, const sigil_value *, sigil_value *);
sigil_status (*set_iterator_contains)(sigil_iterator_handle, const sigil_value *, uint8_t *);
sigil_status (*map_iterator_get)(sigil_iterator_handle, const sigil_value *, sigil_value *);
sigil_status (*set_iterator)(sigil_set_handle, sigil_iterator_handle *);
sigil_status (*map_iterator)(sigil_map_handle, sigil_iterator_handle *);
sigil_status (*iterator_retain)(sigil_iterator_handle);
sigil_status (*iterator_release)(sigil_iterator_handle);
sigil_status (*iterator_next)(
    sigil_iterator_handle,
    uint8_t *has_value,
    sigil_value *out_key,
    sigil_value *out_value
);
```

`option_get` returns `SIGIL_OPTION_EMPTY` for `None`, leaves `*out_value` as
`SIGIL_VALUE_NONE`, and returns `SIGIL_OK` with an owned value for `Some`.
`iterator_next` returns `SIGIL_OK` with `has_value == 0` at end. For a set
iterator, `out_key` receives the element and `out_value` must be `NULL`; for a
map iterator, both outputs are required, must already have tag
`SIGIL_VALUE_NONE`, and receive key/value. Null output pointers are rejected
before dereference. All iterators require `has_value` not to overlap either
value output; map iterators additionally require `out_key != out_value`. Any
alias returns `SIGIL_INVALID_ARGUMENT` before either output is written, and
nonempty value outputs remain unchanged on failure.
Bounds return
`SIGIL_OUT_OF_BOUNDS`; absent map keys return `SIGIL_KEY_NOT_FOUND`.

All returned managed values are owned. `value_release` and `value_clear` release
the payload and reset the tag to `SIGIL_VALUE_NONE`. Iterators and child values
remain valid after their parent is released when independently retained.

Classes, protocol boxes, functions, closures, and callable invocation are not
represented by this ABI. `Ellipsis` and `Object` are type-system values without
stable public payloads and are also rejected. Exported rows containing any of
these values, `Result`, or union fields return the compiler diagnostic
`row_ffi_unsupported_field`.

Every collection constructor receives its complete collection schema, including
element, tuple-member, or map key/value schemas. The schema is required even
when `count == 0`; it defines the type of an empty collection. Constructors
validate every value against that schema and
apply normal duplicate rules (`SIGIL_DUPLICATE_FIELD` is not used for duplicate
set/map members; those operations return `SIGIL_INVALID_ARGUMENT`).
Each constructor requires the exact top-level schema kind for its operation:
`option_some` and `option_none` require `SIGIL_SCHEMA_OPTION`, tuple/array/list/
set constructors require their corresponding kind, and `map_from_pairs`
requires `SIGIL_SCHEMA_MAP`. A mismatched kind returns `SIGIL_TYPE_MISMATCH`
before allocation, including for empty collections.
Fixed-tuple `tuple_from_values` requires `count` to equal its arity and validates
each value against its positional member schema. Variadic `tuple[T, ...]`
accepts any count and validates every element against `T`. A fixed-tuple short or
long input returns `SIGIL_INVALID_ARGUMENT` and leaves its output invalid. Array
constructors require count to equal the declared array length, including zero;
list and set constructors validate homogeneous elements against their element
schema, and map constructors validate keys and values against their schemas.
`option_some` likewise receives the option schema and validates its payload;
`option_none` creates a typed empty option. Input values are retained on
success and unchanged on failure. Every constructor output pointer must not
overlap its input value, value-array, or map-pair storage, including nested
payload storage; overlap returns `SIGIL_INVALID_ARGUMENT` before output
initialization or input inspection.

`row_builder_set_bool` accepts only `0` or `1` and returns
`SIGIL_INVALID_ARGUMENT` for any other byte. All scalar builder setters,
including bool, initialize their descendant output to `SIGIL_INVALID_HANDLE`
before validation. Because the input builder is passed by value, callers must
not alias its storage with the output pointer; this is a caller precondition and
is not runtime-detectable. Callers must use a distinct temporary, release the
source builder after success, then replace their current handle.

FFI row handles expose their retained public projection. Accordingly,
`row_equal` and `row_hash` compare and hash only that projection, and this is
an explicit boundary exception to core Sigil row equality. Projected rows with
hidden fields cannot be used directly or recursively as set/map keys; insertion
and lookup return `SIGIL_TYPE_MISMATCH`. This prevents hidden-field collisions
while keeping public equality/hash consistent.

The complete runtime table, in append-only order, is:

```c
struct sigil_runtime_api {
    size_t size;
    sigil_abi_version version;
    sigil_status (*limits_get)(sigil_resource_limits *);

    sigil_status (*row_retain)(sigil_row_handle);
    sigil_status (*row_release)(sigil_row_handle);
    sigil_status (*row_equal)(sigil_row_handle, sigil_row_handle, uint8_t *);
    sigil_status (*row_hash)(sigil_row_handle, uint64_t *);
    sigil_status (*string_retain)(sigil_string_handle);
    sigil_status (*string_release)(sigil_string_handle);
    sigil_status (*option_retain)(sigil_option_handle);
    sigil_status (*option_release)(sigil_option_handle);
    sigil_status (*tuple_retain)(sigil_tuple_handle);
    sigil_status (*tuple_release)(sigil_tuple_handle);
    sigil_status (*array_retain)(sigil_array_handle);
    sigil_status (*array_release)(sigil_array_handle);
    sigil_status (*list_retain)(sigil_list_handle);
    sigil_status (*list_release)(sigil_list_handle);
    sigil_status (*set_retain)(sigil_set_handle);
    sigil_status (*set_release)(sigil_set_handle);
    sigil_status (*map_retain)(sigil_map_handle);
    sigil_status (*map_release)(sigil_map_handle);
    sigil_status (*iterator_retain)(sigil_iterator_handle);
    sigil_status (*iterator_release)(sigil_iterator_handle);

    sigil_status (*row_get_bool)(sigil_row_handle, sigil_string_view, uint8_t *);
    sigil_status (*row_get_value)(sigil_row_handle, sigil_string_view, sigil_value *);
    sigil_status (*string_view)(sigil_string_handle, const uint8_t **, size_t *);
    sigil_status (*row_get_i8)(sigil_row_handle, sigil_string_view, int8_t *);
    sigil_status (*row_get_i32)(sigil_row_handle, sigil_string_view, int32_t *);
    sigil_status (*row_get_i64)(sigil_row_handle, sigil_string_view, int64_t *);
    sigil_status (*row_get_byte)(sigil_row_handle, sigil_string_view, uint8_t *);
    sigil_status (*row_get_char)(sigil_row_handle, sigil_string_view, uint32_t *);
    sigil_status (*row_get_f32)(sigil_row_handle, sigil_string_view, float *);
    sigil_status (*row_get_f64)(sigil_row_handle, sigil_string_view, double *);
    sigil_status (*row_get_complex)(sigil_row_handle, sigil_string_view, sigil_complex *);
    sigil_status (*row_get_string)(sigil_row_handle, sigil_string_view, sigil_string_handle *);

    sigil_status (*value_retain)(const sigil_value *);
    sigil_status (*value_release)(sigil_value *);
    sigil_status (*value_clear)(sigil_value *);

    sigil_status (*string_from_view)(sigil_string_view, sigil_string_handle *);
    sigil_status (*row_builder_new)(sigil_row_schema_handle, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_bool)(sigil_row_builder_handle, sigil_string_view, uint8_t, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_i8)(sigil_row_builder_handle, sigil_string_view, int8_t, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_i32)(sigil_row_builder_handle, sigil_string_view, int32_t, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_i64)(sigil_row_builder_handle, sigil_string_view, int64_t, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_byte)(sigil_row_builder_handle, sigil_string_view, uint8_t, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_char)(sigil_row_builder_handle, sigil_string_view, uint32_t, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_f32)(sigil_row_builder_handle, sigil_string_view, float, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_f64)(sigil_row_builder_handle, sigil_string_view, double, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_complex)(sigil_row_builder_handle, sigil_string_view, sigil_complex, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_string)(sigil_row_builder_handle, sigil_string_view, sigil_string_handle, sigil_row_builder_handle *);
    sigil_status (*row_builder_set_value)(sigil_row_builder_handle, sigil_string_view, const sigil_value *, sigil_row_builder_handle *);
    sigil_status (*row_builder_finish)(sigil_row_builder_handle, sigil_row_handle *);
    sigil_status (*row_builder_release)(sigil_row_builder_handle);

    sigil_status (*option_some)(sigil_row_schema_handle, const sigil_value *, sigil_option_handle *);
    sigil_status (*option_none)(sigil_row_schema_handle, sigil_option_handle *);
    sigil_status (*tuple_from_values)(sigil_row_schema_handle, const sigil_value *, size_t, sigil_tuple_handle *);
    sigil_status (*array_from_values)(sigil_row_schema_handle, const sigil_value *, size_t, sigil_array_handle *);
    sigil_status (*list_from_values)(sigil_row_schema_handle, const sigil_value *, size_t, sigil_list_handle *);
    sigil_status (*set_from_values)(sigil_row_schema_handle, const sigil_value *, size_t, sigil_set_handle *);
    sigil_status (*map_from_pairs)(sigil_row_schema_handle, const sigil_map_pair *, size_t, sigil_map_handle *);

    sigil_status (*option_is_some)(sigil_option_handle, uint8_t *);
    sigil_status (*option_get)(sigil_option_handle, sigil_value *);
    sigil_status (*tuple_len)(sigil_tuple_handle, size_t *);
    sigil_status (*tuple_get)(sigil_tuple_handle, size_t, sigil_value *);
    sigil_status (*array_len)(sigil_array_handle, size_t *);
    sigil_status (*array_get)(sigil_array_handle, size_t, sigil_value *);
    sigil_status (*list_len)(sigil_list_handle, size_t *);
    sigil_status (*list_get)(sigil_list_handle, size_t, sigil_value *);
    sigil_status (*set_contains)(sigil_set_handle, const sigil_value *, uint8_t *);
    sigil_status (*map_get)(sigil_map_handle, const sigil_value *, sigil_value *);
    sigil_status (*set_iterator_contains)(sigil_iterator_handle, const sigil_value *, uint8_t *);
    sigil_status (*map_iterator_get)(sigil_iterator_handle, const sigil_value *, sigil_value *);
    sigil_status (*set_iterator)(sigil_set_handle, sigil_iterator_handle *);
    sigil_status (*map_iterator)(sigil_map_handle, sigil_iterator_handle *);
    sigil_status (*iterator_next)(sigil_iterator_handle, uint8_t *, sigil_value *, sigil_value *);
};
```

## Additional Rules

Failure, ownership, allocation, retain, and future acceptance-test requirements
are specified in the [ownership and acceptance appendix](030-row-polymorphism-ffi-ownership.md).
