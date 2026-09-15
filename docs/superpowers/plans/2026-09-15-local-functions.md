# Local Functions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Support top-level functions after `main` and nested named functions with lexical capture, recursion, and local generics.

**Architecture:** Keep lexer layout tokens as the source of block boundaries, fix parser block ownership, and represent local named functions as declarations in their enclosing AST block. Reuse the existing closure ABI for local functions, while keeping top-level functions as ordinary LLVM functions. Extend semantic predeclaration and codegen specialization to walk nested declarations using lexical declaration identity.

**Tech Stack:** Python 3.13, pytest, Ruff, llvmlite, LLVM IR, existing Sigil parser/analyzer/codegen/runtime.

## Global Constraints

- No new third-party dependencies.
- Ruff line length remains 120 and `ruff format` is canonical.
- Parser grammar reference is `src/parser/sigil.ebnf`; update it if grammar changes.
- Preserve public imports such as `from src.parser import Parser, ASTNode, ASTType, ParserError`.
- Do not hand-edit `build/*` artifacts.
- Do not promote reserved examples 15-25 without parser support.
- Mypy remains best-effort; check only new errors in touched modules.

---

### Task 1: Preserve Top-Level Block Boundaries

**Files:**
- Modify: `src/parser/statements.py:_get_wrapped_block`
- Test: `tests/parser/test_parser_recovery.py`
- Test: `tests/test_examples.py` or a focused parser test file

**Interfaces:**
- Consumes the existing `TokenIndentation.INDENT`, `DEDENT`, and `NEWLINE` stream.
- Produces sibling AST nodes for top-level declarations after `main`.

- [ ] **Step 1: Write the failing AST regression test**

Parse the exact `docs/examples/01-basics/01-comments-and-layout.sl` source and assert that `PROGRAM.body` contains one `MAIN_DECLARATION` and one `FUNCTION_DECLARATION`, in that order. Assert that `other` is not in `main.children`.

- [ ] **Step 2: Run the focused test**

Run: `uv run pytest tests/parser/test_parser_recovery.py -q`

Expected: the new top-level sibling test fails because `other` is currently nested in `main`.

- [ ] **Step 3: Fix block ownership**

Update `_get_wrapped_block` so it stops before the `DEDENT` that closes its requested indentation depth and consumes only that block's closing token. Do not consume a second consecutive `DEDENT` belonging to the parent block. Keep inner dedents available to the enclosing block loop and continue consuming blank-line `NEWLINE` tokens without changing depth.

- [ ] **Step 4: Run parser and example gates**

Run: `uv run pytest tests/parser/test_parser_recovery.py tests/test_examples.py -q`

Expected: all focused parser tests pass, including the exact comments/layout example.

- [ ] **Step 5: Commit**

```sh
git add src/parser/statements.py tests/parser/test_parser_recovery.py tests/test_examples.py
git commit -m "fix(parser): preserve top-level declarations after blocks"
```

### Task 2: Parse and Analyze Nested Named Functions

**Files:**
- Modify: `src/parser/statements.py:_statement`
- Modify: `src/analyzer/statements.py:_visit_function_body`
- Modify: `src/analyzer/analyzer.py` local declaration registration helpers
- Modify: `src/analyzer/symbols.py` only if a declaration identity is required
- Test: `tests/parser/test_parser_inline_functions.py` or a new focused parser test
- Test: `tests/analyzer/test_functions_and_calls.py` or a new focused analyzer test

**Interfaces:**
- Nested `fn` is parsed as `ASTType.FUNCTION_DECLARATION` wherever `_statement` is called inside a wrapped block.
- Semantic registration accepts `ASTFunctionDeclaration` with `type_parameters` and `type_parameter_bounds`.
- Local declarations are visible after declaration and can resolve their own name while their body is analyzed.

- [ ] **Step 1: Write parser tests**

Add tests for a function inside `main` and inside an `if` body. Assert the nested declaration stays in that block and has its declared name and parameters.

- [ ] **Step 2: Write semantic tests**

Cover these sources:

```sigil
fn main() -> None:
    let base: int32 = 10
    fn add(value: int32) -> int32:
        return value + base
    let result: int32 = add(2)
```

```sigil
fn main() -> None:
    fn countdown(n: int32) -> int32:
        if n == 0:
            return 0
        return countdown(n - 1)
```

Also assert that calling a local function before its declaration fails, and that a nested `fn main` reports a semantic error.

- [ ] **Step 3: Run tests to verify failures**

Run: `uv run pytest tests/parser/test_parser_inline_functions.py tests/analyzer/test_functions_and_calls.py -q`

Expected: new nested-function cases fail before implementation.

- [ ] **Step 4: Implement local signature registration**

When analyzing a function body, scan each block's statements in source order. On a local `FUNCTION_DECLARATION`, create its `FunctionSymbol` in the current scope before analyzing its body, then analyze that body in a child scope. Reuse top-level parameter/type-parameter conversion and bounds validation. Reject `main` unless the declaration is the program's top-level `MAIN_DECLARATION`.

- [ ] **Step 5: Preserve lexical lookup and recursion**

Ensure the local function symbol is available from its own child scope while its body is visited. Do not predeclare later sibling declarations. Record the function type on the declaration node and preserve existing return-path checks.

- [ ] **Step 6: Run analyzer tests**

Run: `uv run pytest tests/analyzer/test_functions_and_calls.py tests/analyzer/test_callable_signatures.py -q`

Expected: existing and new analyzer tests pass.

- [ ] **Step 7: Commit**

```sh
git add src/parser/statements.py src/analyzer/statements.py src/analyzer/analyzer.py src/analyzer/symbols.py tests/parser/test_parser_inline_functions.py tests/analyzer/test_functions_and_calls.py tests/analyzer/test_callable_signatures.py
git commit -m "feat(analyzer): support nested function declarations"
```

### Task 3: Lower Local Functions as Closures

**Files:**
- Modify: `src/codegen/expressions.py`
- Modify: `src/codegen/statements.py`
- Modify: `src/codegen/base.py`
- Test: `tests/codegen/test_codegen_contract.py` or a new local-functions codegen test
- Test: `tests/e2e/test_native_builtins.py` or a new native local-functions test

**Interfaces:**
- Local declarations lower to the existing callable value `{function pointer, environment pointer}`.
- Top-level declarations continue through `_emit_function` as ordinary LLVM functions.
- New helper accepts an `ASTNode` declaration, concrete `FunctionType`, LLVM function name, and active capture environment, and returns the closure value plus its captured-value metadata.

- [ ] **Step 1: Add failing codegen tests**

Add native cases for a local function capturing `base`, a local recursive `countdown`, and a local function declared inside an `if`. Assert executable output or return status.

- [ ] **Step 2: Run focused tests**

Run: `uv run pytest tests/codegen tests/e2e/test_native_builtins.py -q -k 'local or closure'`

Expected: local declaration is unsupported or produces no callable value.

- [ ] **Step 3: Share closure lowering**

Extract the common parts of `_emit_lambda` into a helper used by lambdas and named local functions: capture discovery, environment type creation, destructor creation, environment allocation, capture retention, function body setup, and closure value construction. Named functions use statement-body lowering instead of the expression-only lambda restriction.

- [ ] **Step 4: Emit local declaration statements**

Extend `_emit_function_block` and `_emit_main` to handle `FUNCTION_DECLARATION`. Emit the local closure at declaration point, store it in a local slot, track it for cleanup, and make later identifier/call lowering load that slot.

- [ ] **Step 5: Handle recursive references**

While emitting a local declaration, bind its own name to the current LLVM function and active environment before emitting the body. Recursive calls use that direct pair and do not add the function's own closure to its capture list. Restore the previous binding after emission.

- [ ] **Step 6: Run native tests**

Run: `uv run pytest tests/codegen tests/e2e -q -k 'local or closure'`

Expected: capture, conditional declaration, cleanup, and recursion cases pass.

- [ ] **Step 7: Commit**

```sh
git add src/codegen/base.py src/codegen/expressions.py src/codegen/statements.py tests/codegen tests/e2e
git commit -m "feat(codegen): lower nested functions as closures"
```

### Task 4: Specialize Generic Local Functions

**Files:**
- Modify: `src/analyzer/generics.py`
- Modify: `src/analyzer/statements.py`
- Modify: `src/codegen/base.py`
- Modify: `src/codegen/expressions.py`
- Test: `tests/analyzer/test_functions_and_calls.py`
- Test: `tests/codegen/test_generic_functions.py`
- Test: a new `tests/e2e/test_native_local_functions.py`

**Interfaces:**
- Each declaration receives a stable lexical key, such as its AST declaration identity during one compilation, carried in node metadata and never based on name alone.
- `_generic_function_specializations` walks top-level and nested declarations and returns specializations keyed by declaration key and concrete type arguments.
- `_specialized_function_name` includes the declaration key plus existing type-argument mangling, preventing same-name collisions.

- [ ] **Step 1: Add semantic generic tests**

Cover explicit and inferred local calls:

```sigil
fn main() -> None:
    fn identity[T](value: T) -> T:
        return value
    let number: int32 = identity(4)
    let text: string = identity[string]('ok')
```

Add a recursive generic function and two same-named generic declarations in different blocks. Assert resolved type arguments and specialized signatures are recorded.

- [ ] **Step 2: Add failing codegen tests**

Compile and run local generic calls with at least `int32` and `string`, and assert LLVM contains distinct specialized symbols for two lexical declarations with the same source name.

- [ ] **Step 3: Extend nested declaration discovery**

Make specialization collection traverse declaration nodes inside function bodies, retain the owning declaration key, and propagate substitutions through nested generic calls. Skip unresolved type parameters exactly as current top-level collection does.

- [ ] **Step 4: Emit concrete local specializations**

For each concrete local specialization, substitute parameter/return/capture types, generate a stable LLVM function name, and emit the closure using the same active environment rules as non-generic locals. Recursive generic calls select the current concrete specialization.

- [ ] **Step 5: Run generic tests**

Run: `uv run pytest tests/analyzer/test_functions_and_calls.py tests/codegen/test_generic_functions.py tests/e2e/test_native_local_functions.py -q`

Expected: all generic local tests pass, including recursion and same-name declarations.

- [ ] **Step 6: Commit**

```sh
git add src/analyzer/generics.py src/analyzer/statements.py src/codegen/base.py src/codegen/expressions.py tests/analyzer/test_functions_and_calls.py tests/codegen/test_generic_functions.py tests/e2e/test_native_local_functions.py
git commit -m "feat(codegen): specialize generic local functions"
```

### Task 5: Documentation and Full Verification

**Files:**
- Modify: `docs/lang/01-basics/07-functions.md` or the current function reference file
- Modify: `docs/examples/01-basics/01-comments-and-layout.sl` only if the example needs an execution-safe adjustment
- Test: `tests/test_examples.py`

- [ ] **Step 1: Document semantics**

Document top-level declarations after `main`, local lexical capture by value, declaration-order visibility, recursion, and generic local functions. State that termination analysis is not part of semantic analysis and belongs to a future linter.

- [ ] **Step 2: Run formatting and lint**

Run: `uv run ruff format --check ./src && uv run ruff check ./src ./tests`

Expected: both commands pass, or only documented pre-existing failures remain outside touched files.

- [ ] **Step 3: Run focused parser/example tests**

Run: `uv run pytest tests/parser tests/test_examples.py -q`

Expected: all parser tests and example parse tests pass.

- [ ] **Step 4: Run fast suite**

Run: `uv run pytest tests -q -m "not e2e and not performance"`

Expected: no failures.

- [ ] **Step 5: Run full suite**

Run: `uv run pytest tests -q`

Expected: no failures; reserved examples may remain strict xfails.

- [ ] **Step 6: Run scoped mypy**

Run: `uv run mypy src/parser/statements.py src/analyzer/statements.py src/analyzer/generics.py src/codegen/base.py src/codegen/expressions.py src/codegen/statements.py 2>&1 | tail -40`

Expected: known mixin errors may remain; inspect output for new errors caused by this feature.

- [ ] **Step 7: Commit documentation and final changes**

```sh
git add docs tests
git commit -m "docs: document local functions and closures"
```
