---
sep: 133
status: proposed
proposed: 2027-01-02
approved:
implemented:
superseded-by:
categories: [metaprogramming, type-system, toolchain]
depends-on: [013, 017, 046, 051, 058]
related: [014, 016, 021, 027, 034, 049, 063, 075, 078, 099]
---

# External Protocol Derivation

> **Status:** proposed. Reflection, external derivation and typed code generation
> form one design. The library interfaces below are unavailable today.

## Motivation

A package author can define a protocol today. A class with matching methods
already satisfies it. The author cannot teach `@derive` how to write those
methods for downstream types. The analyzer knows specific recipes, including
`Default`, `FromJson`, `ToJson`, `Settings` and `FromRow`. A package that
describes a web schema has to ask each user to list fields a second time.

Suppose `Product` gains a public boolean `available`. A hand-written
`schema() -> string` can still type-check while describing only `id` and
`name`. Let the package author specify the mapping once. Recompile the
schema when public fields change. Keep the resulting method subject to
ordinary type, effect and visibility checks.

Three capabilities need one contract. Reflection supplies an immutable
description of the input. A protocol names the requested behavior and
selects one recipe. Typed builders return declarations to the analyzer.
No package needs a compiler plugin, executable build script or runtime
reflection table.

## Proposed interfaces

### Who writes what

| Author | Writes | When it runs |
| --- | --- | --- |
| Library | A protocol, ordinary consumers and one optional `@derive_for` recipe | The compiler runs the recipe only for explicit requests |
| Type owner | `@derive(Schema)` on a class, record or enum, or ordinary methods by hand | During analysis of that declaration |
| Application | Calls a method or a generic function bounded by the protocol | As ordinary compiled code |

### Registration and grammar

Keep the existing `derived_declaration` production, including its single
attribute and optional `export`. Resolve imported aliases to protocol
identity. The following delta extends [sigil.ebnf](../../src/parser/sigil.ebnf).
The `source_item` line adds one alternative to the existing alternatives.

```ebnf
source_item += derivation_recipe ;
derivation_recipe = "@", "derive_for", lparen, identifier, rparen,
                    newline, function_declaration ;
```

Recognize this exact attribute contextually before ordinary decorator
lowering. Outside the attribute `derive_for` remains an identifier. The
function must be a private, top-level, non-generic `pure fn` in the module
that declares the protocol. It takes exactly one `TypeInfo` and returns
`Result[Derivation, DeriveError]`. No default parameters, additional
decorators, asynchronous execution or reloadable bodies. A recipe is an
entry point for the compile-time evaluator, never a runtime callable.

Exporting the protocol makes its recipe available with that protocol.
Users import the protocol alone. Re-exports retain the original recipe.
Only the declaring module can register one. Competing implementations
belong to different protocols. The target owner decides whether to opt in.
No automatic derivation follows from a failed bound or a missing method.

### Reflection in `std.meta`

The names below are proposed public interfaces. Descriptors are immutable
compiler values. Lists returned by queries are fresh snapshots in declaration
order. Editing a list cannot mutate the compiler. Queries are pure.

- `type_info[T]() -> TypeInfo` is available in a recipe, its pure helpers
  and a `comptime` expression. It accepts a resolved type visible at the
  call site. For example, `comptime type_info[Product]().name` can become
  an ordinary string. A descriptor cannot escape into a runtime value.
- `TypeInfo` exposes `name: string`, `module_name: string`, `kind: TypeKind`,
  `type: TypeRef`, `arguments: list[TypeRef]`, `public_fields: list[FieldInfo]`,
  `methods: list[MethodInfo]`, `variants: list[VariantInfo]`,
  `attributes: list[AttributeInfo]` and `has_hidden_fields: bool`. `error(message: string) -> DeriveError` selects
  the deriving declaration as the diagnostic site.
- `TypeKind` distinguishes `Primitive`, `Class`, `Record`, `Enum`,
  `Protocol`, `Tuple`, `Collection`, `Function`, `Parameter` and `Other`.
  A descriptor exposes the target's own public instance fields. Record
  fields follow normal record visibility. Exclude private and static
  storage. Inherited members participate in collision and conformance
  checks and never enter the field list. `has_hidden_fields` is true when the
  target has private or inherited instance fields, without naming them, so
  that a recipe can refuse a type that it would describe only in part.
- `FieldInfo` exposes `name: string`, `type: TypeRef`, `has_default: bool`,
  `mutable: bool`, `attributes: list[AttributeInfo]` and
  `error(message: string) -> DeriveError`. A default is never evaluated
  during inspection. `VariantInfo` exposes `name: string` and
  `fields: list[FieldInfo]` for one enum case, empty for a unit case.
- `MethodInfo` exposes `name: string`, `is_static: bool`,
  `parameters: list[Parameter]`, `result: TypeRef`, `effects: list[string]`
  and `is_pure: bool` for visible, explicitly declared methods. Parameters
  exclude the receiver. `Parameter` holds `name: string` and `type: TypeRef`.
  Effect names use their resolved module identity.
- `TypeRef` is an opaque identity with `name: string`, `module_name: string`,
  `kind: TypeKind`, `arguments: list[TypeRef]`, `is_type[T]() -> bool` and
  `info() -> TypeInfo`. Identity follows ordinary type equality, including
  transparent aliases. Refinement constraints remain visible to the checker.
  A private implementation type behind a public abstraction stays opaque.
  Traverse recursive shapes explicitly with `info()`, never eagerly.

- `AttributeInfo` has `name: string`, `module_name: string` and
  `arguments: list[tuple[string, string]]`. Expose only documented public
  attribute metadata, with canonical literal spellings and empty keys for
  positional arguments. Do not expose expressions, paths or source text.
  Unknown attributes remain errors.

### Field attributes

A field of a class or record may carry one attribute for each protocol that
its type derives. The attribute is named as the protocol, and its arguments
are literals, positional or named.

```sigil
@derive(Schema)
record User:
    @Schema(name='user_name')
    name: string
```

The recipe of `Schema` reads it in `field.attributes` and rejects a key that
it does not know with `field.error`. A recipe sees only the attributes named
after its protocol. An attribute for a protocol that the type does not derive
is an error. The grammar change is an optional attribute before a
`class_attribute` in `src/parser/sigil.ebnf`.

### Typed declaration builders

Use `Derivation.static_string(name: string, value: string) -> Derivation`
for the common case of one public static method returning a constant.
The value is a literal even when it contains quotes, braces or newlines.
The compiler never parses a string as source.

For a protocol with several methods, or one that reads a value at runtime,
`std.meta` also provides these pure builders. All outputs are immutable and
owned by the current evaluation.

- `Derivation.of(methods: list[Method], helpers: list[Function] = []) -> Derivation`
  groups one atomic expansion. Methods implement requirements. Functions
  are private to the expansion and receive fresh, unforgeable identities.
- `Method.implement(name: string, body: Expr) -> Method` takes its full
  signature, receiver, visibility and effect ceiling from the corresponding
  protocol requirement after substituting `Self`. This also handles static
  requirements. Parameter references use zero-based indices after `self`.
- `Function.define(name: string, parameters: list[Parameter], result: TypeRef, body: Expr) -> Function`
  describes a private, pure helper. Its name is for diagnostics. Use
  `Expr.helper(function: Function, arguments: list[Expr]) -> Expr` to call
  it. Forward references by name and recursive helper graphs are rejected.
- `Expr.receiver() -> Expr`, `Expr.argument(index: int64) -> Expr` and
  `Expr.field(receiver: Expr, field: FieldInfo) -> Expr` describe a value
  read. Require a compatible receiver and accessible field. A static method
  has no receiver. Helper arguments belong to the helper's own signature.
- `Expr.literal[T](value: T) -> Expr` embeds a materializable SEP-051
  constant. `Expr.call(target: MethodInfo, arguments: list[Expr]) -> Expr`
  calls a visible static method. `Expr.invoke(receiver: Expr, target: MethodInfo, arguments: list[Expr]) -> Expr`
  calls a visible instance method using ordinary dispatch.
- `Expr.choose(condition: Expr, yes: Expr, no: Expr) -> Expr` is a lazy
  conditional. `Expr.record(target: TypeRef, fields: list[tuple[FieldInfo, Expr]]) -> Expr`
  builds a record using ordinary construction rules, including defaults.

An expression body supplies the return value. For a `None` result the
expression must have type `None`. Compiler checks apply to every node,
including unselected branches. No unchecked type cast or primitive that
injects arbitrary IR is exposed. Descriptors and builders are unavailable
to FFI and cannot be converted to addresses.

`DeriveError` carries a user message and a compiler-owned location.
Returning `Err` rejects the expansion. Invalid builder use reports a
diagnostic during expansion with the originating recipe location.

## Complete examples

### Baseline available today

Put these files in one directory. Run `sigil run main.sl` there. A
structural protocol needs no explicit declaration on the class.

`web_schema.sl` (library author):

```sigil
export protocol Schema:
    static fn schema() -> string

export fn describe[T: Schema]() -> string:
    return T.schema()
```

`product.sl` (type owner):

```sigil
export class Product:
    pub id: int64
    pub name: string

    pub fn new(id: int64, name: string):
        self.id = id
        self.name = name

    pub static fn schema() -> string:
        return '{"type":"object","properties":{"id":{"type":"integer"},"name":{"type":"string"}}}'
```

`main.sl` (application author):

```sigil
from product import Product
from web_schema import describe

fn main() -> None:
    let item = Product(7, 'Café')
    print(item.name)
    print(describe[Product]())
```

Expected stdout for both versions:

```text
Café
{"type":"object","properties":{"id":{"type":"integer"},"name":{"type":"string"}}}
```

Remove the static method and the call fails its `Schema` bound. Adding
`@derive(Schema)` alone currently fails because no built-in recipe knows
that protocol. The next example supplies exactly the missing rule.

### External recipe proposed here

Replace the library and type files below. Keep `main.sl` byte for byte.
The library maps primitive field types by identity. The example emits
only source identifiers as property names and a fixed set of JSON type
labels. A library accepting arbitrary user labels must escape them with
a JSON encoder. This example is a small schema generator, not a complete
OpenAPI implementation.

`web_schema.sl`:

```sigil
from std.meta import TypeInfo, TypeRef, Derivation, DeriveError

export protocol Schema:
    static fn schema() -> string

export fn describe[T: Schema]() -> string:
    return T.schema()

pure fn json_kind(kind: TypeRef) -> Option[string]:
    if kind.is_type[int32]() or kind.is_type[int64]():
        return 'integer'
    if kind.is_type[string]():
        return 'string'
    if kind.is_type[bool]():
        return 'boolean'
    return None

@derive_for(Schema)
pure fn derive_schema(t: TypeInfo) -> Result[Derivation, DeriveError]:
    let parts: list[string] = []
    if t.has_hidden_fields:
        return Err(t.error('Schema needs every field to be public'))
    for field in t.public_fields:
        let kind = json_kind(field.type)
        if kind is not string:
            return Err(field.error(`Unsupported field type: {field.type.name}`))
        parts.append(''.join(['"', field.name, '":{"type":"', kind, '"}']))
    let text = ''.join(['{"type":"object","properties":{', ','.join(parts), '}}'])
    return Ok(Derivation.static_string('schema', text))
```

`product.sl`:

```sigil
from web_schema import Schema

@derive(Schema)
export class Product:
    pub id: int64
    pub name: string

    pub fn new(id: int64, name: string):
        self.id = id
        self.name = name
```

For this input, `static_string` builds the manual method above with the
computed literal. No product instance is constructed to inspect the type.
Adding `pub available: bool = true` after `name` adds
`"available":{"type":"boolean"}` as the last property on recompilation.
Changing only an instance value leaves the schema unchanged.

For the failure case, instead add `pub price: float64 = 0.0`. The method
cannot be built. The recipe explicitly refuses `float64`. Adding a mapping
to `number` in the library fixes all consumers on their next build.
Alternatively remove the derive request and supply a manual implementation.

### Generating behavior from an instance

This proposed single-file program generates a method that returns a field
from its receiver. Unlike the constant example the value is read on each
invocation. No reflective lookup survives into the executable.

```sigil
from std.meta import TypeInfo, Derivation, DeriveError, Method, Expr

protocol Named:
    fn label(self) -> string

@derive_for(Named)
pure fn derive_label(t: TypeInfo) -> Result[Derivation, DeriveError]:
    for field in t.public_fields:
        if field.name == 'name':
            if not field.type.is_type[string]():
                return Err(field.error('Expected a string field named name'))
            let read = Expr.field(Expr.receiver(), field)
            return Ok(Derivation.of([Method.implement('label', read)]))
    return Err(t.error('Missing public name field'))

@derive(Named)
class City:
    pub name: string

    pub fn new(name: string):
        self.name = name

fn main() -> None:
    let city = City('Recife')
    print(city.label())
    city.name := 'Belém'
    print(city.label())
```

Expect `Recife` then `Belém`. The generated body is equivalent to
`return self.name`. A private field cannot be selected even when its name
matches. A recipe returning an integer expression instead fails the
ordinary return type check against `Named.label`.

## Semantics

### Resolution, staging and hygiene

1. Parse attributes, collect module symbols, protocol requirements and
   typed target headers. Resolve the canonical identity of every requested
   protocol before choosing an implementation. Preserve all existing
   built-in eligibility checks and diagnostics. No override of a built-in
   recipe is permitted.
2. Type-check recipe functions and reachable pure dependencies in the
   defining module. Evaluate them only on explicit requests using the
   SEP-051 evaluator. Access to `std.meta` is an additional compile-time
   capability here. Ordinary `comptime` still returns only values.
3. Freeze one public snapshot per target before expanding any request.
   Exclude generated methods, including sibling requests. Reading the
   type being described never forces its own expansion. Track further
   descriptor reads lazily. Reject a dependency on a pending generated
   body or a cycle in the evaluation graph with its dependency path.
4. Execute requests left to right. Collect all outputs before insertion.
   Resolve library symbols at definition and receiver fields by descriptor
   identity. Public method names must match protocol requirements exactly.
   Bind helper symbols hygienically, disjoint from caller locals, imports,
   other recipes and user-defined functions. No ambient name lookup.
5. Check the group in the target context for layout, visibility, ordinary
   type inference, effects, purity, refinements, contracts, linear values,
   overrides and protocol conformance. Check every inherited requirement.
   A conforming explicit or inherited method may satisfy a requirement
   omitted from the output. Never replace it with a generated definition.
   Reject duplicate output even if two bodies are identical.
6. Commit the group only if every output is valid. Analyze downstream
   calls normally. Lower generated code through the same native LLVM path
   as hand-written code with source attribution to the request and recipe.

A library sees the intersection of public metadata and what is visible at
the request site. A recipe in the same file has no extra privilege to
inspect private storage. Descriptors carry no runtime values or source
buffers. An attribute cannot grant broader access. Runtime helper calls
must use accessible symbols. Helper construction cannot smuggle access
to private declarations across modules.

### Targets and specialization

Classes follow ordinary static and instance dispatch. Respect existing
restrictions on abstract classes and inherited implementations. Records
and enums use the analyzer's existing derived member tables and may satisfy
requirements without adding method syntax to their declarations. Never
change field layout, discriminants, `@repr(C)` size or alignment. Enums
expose their ordered variants and payload fields via `variants`.

For a generic target check the recipe declaration once and expand when a
concrete specialization is requested. Cache by canonical target arguments,
protocol identity and observable inputs. A recipe can reject one
specialization without rejecting a different one. Report failures at
the use with notes at the declaration and recipe. A generic caller may
assume only bounds established by the ordinary analyzer. A recipe cannot
invent an unproven bound. Support generic protocols only where existing
`@derive` syntax and a unique ordinary substitution resolve every parameter.
Reject ambiguous protocol arguments rather than guessing.

### Determinism and resource limits

Execute in the compile-time interpreter. No host calls, imports with
runtime initialization as part of evaluation, filesystem, process,
network, environment, wall clock, randomness, FFI, task creation or
external plugins. A trusted `pure` declaration on an extern is insufficient
permission to execute it. Restrict calls to evaluator-supported pure
operations and the documented compiler intrinsics. Inspect transitive
calls, even through callbacks.

Charge descriptor walks, allocations, builder nodes and materialized
constants to the same evaluation budget as ordinary compile-time work.
Preserve stricter existing limits. Proposed additional ceilings are
10,000 output nodes, 1 MiB of literal data per request and 100,000 output
nodes per module. Count repeated materialization, including shared subtrees.
Check cancellation during evaluation and validation. Release every
temporary and discard unpublished expansions on interruption. No fallback
to runtime generation. All checks hold with optimization enabled.

## Error handling

Use the existing invalid-derivation diagnostic family (`E0410`) for a
missing recipe, invalid target, duplicate request, inaccessible member,
conflicting output or recipe rejection. Anchor the primary diagnostic at
the smallest actionable source location. For `field.error` use the field.
For a registration error use `@derive_for`. Preserve ordinary diagnostic
codes for errors inside a recipe or generated method, including type
mismatches. Report exhaustion as `E0409` under SEP-051. Include the
protocol, target, recipe definition and specialization chain as notes
without disclosing inaccessible names.

Expected diagnostic for the unsupported price field:

```text
error[E0410]: Cannot derive Schema for Product
  --> product.sl
  |     pub price: float64 = 0.0
  |                ^^^^^^^
  = note: Unsupported field type: float64
  = note: requested by @derive(Schema) on Product
  = note: in web_schema.derive_schema
  = help: Support this field in the recipe or implement schema() manually
```

An ordinary missing requirement without a derive request remains `E0304`.
Reject duplicate methods at the later request with a note pointing to the
earlier definition. A failure leaves no stub visible to independent
modules. Suppress follow-on missing-method errors caused solely by that
failed expansion. Keep text and SEP-034 structured locations consistent.

## Implementation notes

Recipes run in the native compile-time evaluator, which still differs from
the reference (issue 890). Close that issue before the recipes.

- Extend the native parser's attribute dispatch in `parser_decorators.sl`
  and the grammar together. Preserve existing decorator parsing except
  for the new reserved attribute form. Diagnose any conflicting prior
  use of that spelling with a migration note to rename the decorator.
- Extend the analyzer's module exports with a recipe reference keyed by
  protocol identity. Retain the typed recipe and its private pure helpers
  in the compile-time package artifact, never in a runtime registry.
- In `07-derived_classes.sl.inc` and `07-derived_rows.sl.inc`, resolve
  built-ins as today. Delegate eligible external protocols to a common
  expansion path. Check enum requests explicitly instead of assuming
  every derived enum requests ordering. Retain the specialized JSON,
  settings, SQLite and core generators during rollout.
- Implement descriptors and builders in Sigil with evaluator-owned IDs.
  Validate provenance, field ownership and argument indices on every use.
  Lower validated nodes to ordinary typed declarations. No parsing of
  generated text, LLVM plugins or new system dependency. Preserve the
  existing source map for both definition and call sites.
- Cache only successful validated expansions. Include the compiler and
  metadata schema, canonical protocol, target identity and arguments,
  recipe body, transitive helper bodies, emitted dependencies, target
  configuration and every observed descriptor including absence and order.
  A changed private recipe helper can change generated code without
  changing a public signature. Register those reads with SEP-127 if
  available. Otherwise recompute on every build. Never share descriptors
  across evaluation lifetimes.

## Performance and memory

For F public fields and B bytes of output, the schema example should take
O(F + B) work and temporary storage with one final join. A request that
walks dependencies pays for each observed descriptor. Arbitrary recipes
are bounded by evaluator and output limits, not a promised linear cost.
Retain only the normal emitted literals and reachable code at runtime.

Under `tests/benchmarks/derivation/` compare hand-written methods and
generated equivalents on 1, 32 and 256 fields across 1, 100 and 1,000
types. Include generic instantiations, several protocols per type, cold
and warm checks and a single edited field or imported helper. Separate
analysis, evaluation, validation, code generation and executable startup.
Record compiler, LLVM, CPU, OS, normal and optimized flags, median, p95,
peak RSS, output size and allocation counts over 20 paired trials.

Acceptance targets are zero runtime metadata lookups, no evaluator symbols
or allocations attributable to reflection at runtime, equal observable
output and no more than 5% median overhead checking projects with no
external derives. Report measurements before enabling release support.
These are targets, not measured results.

## Alternatives considered

- **Manual structural conformance.** Keep it for custom behavior. It
  duplicates the mapping when a library can infer it from many types.
- **Add every protocol to the compiler.** This ties third-party release
  schedules to the compiler. Existing built-ins retain their current path.
- **General syntax macros.** SEP-027 operates on syntax before analysis.
  This feature requires resolved identities and a narrow declaration
  interface. No shared dependency on a future macro implementation.
- **Runtime reflection.** This would ship type metadata and defer failures
  until application execution. The schema example needs only a constant.
- **Three independent proposals.** The lifetime of a descriptor, the
  authority to generate a member and the validation of its body depend
  on the same expansion boundary. Review and approve them together.

## Decisions

- Only the module that declares a protocol registers its recipe.
- A recipe sees the public instance fields of the target and `has_hidden_fields`.
- Attributes are part of the first version.
- The first version has no iteration or match at run time, so it generates no `ToJson` for enums.

## Decisions for review

| Question | Recommendation and trade-off | Decision or evidence still needed |
| --- | --- | --- |
| Attribute syntax? | `@Protocol(...)` before a field. It needs no registry of attribute names, since the derived protocol is the name. | Confirm the syntax. |

## Validation

1. Compile and run the three baseline files. Remove the method, then add
   the unsupported derive request to establish both negative controls.
   After implementation run the external version unchanged and compare
   stdout and parsed JSON with the baseline on each supported native target.
2. Test the `City` method with two objects and mutation. Compare with a
   hand-written method in both optimization modes. Verify an instance
   method cannot reference another receiver's private field.
3. Add, reorder, rename and remove fields. Compare derived output with an
   independently written expected schema. Confirm omitted static, inherited
   and private fields. Reject unsupported fields at their own spans.
4. Cover a record, an enum with payloads, nested descriptors, empty shapes,
   transparent aliases, refinement constraints, generic successes and
   failures, inherited requirements, import aliases, package re-exports
   and two protocols with identical short names.
5. Reject registration from another module, duplicate recipes, overrides
   of built-ins, impure callbacks, unknown helper symbols, invalid argument
   indices, cycles, bad return types and output collisions. Exercise exact
   output limits and one over each, cancellation and cleanup after errors.
6. Verify ordinary `comptime` still cannot return syntax or a descriptor.
   Reject escaped metadata in globals, containers, closures and FFI.
   Compare diagnostics with structured output and check generated symbols
   for private helper collisions and runtime metadata leakage.
7. Change only the generator body, a transitive helper and an observed
   field in separate builds. Compare incremental builds against clean
   builds. Run existing derive examples for JSON, SQLite, settings and
   core protocols to guard compatibility.

## Not included

Iteration over fields or variants while the program runs, so a recipe cannot
build an encoder that visits each enum case. General source rewriting, runtime
reflection, new public top-level types,
public free functions generated into user modules, arbitrary statement
trees, automatic wire format selection and
replacing the existing built-in generators are outside this proposal.

## Delivery and references

One proposal and one approval decision cover all three capabilities.
Deliver in reviewable stages within this SEP. First implement descriptors
and negative escape tests, then registration and constant methods, then
typed expression helpers, specializations, diagnostics and incremental
invalidation. Keep delivery partial until both downstream examples, all
target kinds and the validation matrix work. Publish a guide and runnable
package example alongside implementation.

- [Structural protocols](017-protocols.md) and [core derivations](058-core-protocols.md#deriving)
- [Purity](046-pure-functions.md) and [compile-time execution](051-compile-time-execution.md)
- [Hygienic macros](027-macros.md) and [decorators](014-decorators.md)
- [Structured diagnostics](034-structured-diagnostics.md) and [incremental compilation](https://git.rdenadai.dev/rdenadai/sigil/pulls/899)
- [Existing web service models](../examples/04-expert/34-web-service/store.sl)

## Revision history

### Update — 2027-01-02

Review before approval. Added `has_hidden_fields`, removed attributes from the first version, returned `Option[string]` from `json_kind` in the example, stated the dependency on the native evaluator (issue 890) and the limits of the builders. Fixed the `City` example, which assigned a field with `=`, and the link to SEP-127. Compatibility: none, the proposal is not implemented.

Recorded the answers under Decisions. Restored `attributes` in the first version and added the field attribute syntax that feeds them, which the language does not have today. The status stays proposed.
