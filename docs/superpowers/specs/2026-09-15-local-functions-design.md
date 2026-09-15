# Local Functions Design

## Goal

Allow function declarations at any valid block level while preserving top-level
function declarations after `main`. Local functions use lexical capture and
support recursive and generic calls.

## Semantics

- `fn main` is valid only at program top level.
- A local function name is visible from its declaration to the end of its
  enclosing block. Local declarations are not hoisted.
- Top-level functions remain ordinary functions and can appear before or after
  `main`, including after comments and blank lines.
- Local functions capture external values by value, using the existing closure
  representation and ownership rules used by lambdas.
- A declaration inside a conditional or loop creates a closure when execution
  reaches that declaration.
- A local function may call itself recursively. Its own closure is not stored in
  its capture environment, avoiding a reference cycle.
- The compiler does not attempt to prove termination. Infinite recursion is a
  runtime failure; termination analysis belongs to a future linter.
- Local generic functions support explicit type arguments, inference, bounds,
  specialization, and recursive calls. Specializations are keyed by lexical
  declaration identity, preventing collisions between same-named functions in
  different scopes.

## Parser

Fix block parsing so each wrapped block consumes only its own closing `DEDENT`.
The parser must produce sibling top-level nodes for a function declared after
`main`, even when comments and blank lines separate them. Function declarations
inside ordinary blocks remain `FUNCTION_DECLARATION` nodes in that block.

## Semantic Analysis

Register each local function signature in its enclosing scope before analyzing
its body. Analyze parameters and body in a child scope, resolving captures via
the existing lexical lookup behavior. Reject nested `main`; retain existing
checks for duplicate names, calls, arguments, returns, generic inference, and
type parameter bounds.

## Code Generation

Share closure lowering between lambdas and local functions. Local functions
with statement bodies use the existing function-block lowering and closure
environment ABI. Recursive references target the current LLVM function and
environment directly rather than creating a self-capture. Generic local
declarations are monomorphized for each concrete call and receive stable names
derived from lexical declaration identity plus type arguments.

Top-level functions continue to be emitted as ordinary LLVM functions. Existing
closure retention, release, branch cleanup, and loop cleanup behavior applies to
local function values.

## Verification

- Parser regression for `01-comments-and-layout.sl` and top-level declarations
  after `main`.
- Semantic tests for lexical visibility, capture, shadowing, nested `main`, and
  recursion.
- Native tests for local closures, recursive functions, conditional and loop
  declarations, and capture-by-value behavior.
- Generic tests for inference, explicit specialization, bounds, recursion, and
  same-name declarations in separate scopes.
- Run Ruff, focused tests, fast tests, and full tests.
