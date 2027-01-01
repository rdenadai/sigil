# Native frontend bootstrap

The native executable combines the lexer, parser, analyzer, LLVM code
generator and CLI. The checkout launchers select the directory specified by
`SIGIL_TOOLCHAIN`, then the local `build/installed` bundle when the variable is
unset. With neither, they fail: the Python compiler is only the historical
reference and stage zero of the bootstrap.
The `uv run` commands below explicitly invoke the reference entry points.
To build a development seed with the reference compiler, run

```sh
uv run python -m src.frontend.build build/sigil-frontend
export SIGIL_NATIVE_FRONTEND="$PWD/build/sigil-frontend"
uv run sigil check docs/examples/01-basics/02-variables.sl
uv run pytest -xq tests/frontend/test_native_syntax_parity.py::test_lexer_rejections_keep_locations
```

The environment variable selects the experimental frontend adapter for
`sigil check`, `sigil build`, `sigil run`, `sigil fmt`, and `sigil test`. The
Python CLI sends source snapshots to the executable and uses its AST,
diagnostics and semantic metadata. The stage-0 bootstrap starts from a
checkout using the Python compiler. The standalone commands below use the
native frontend and LLVM code generator.

### The three modes of the native path

| Mode | What runs | What it shows |
|---|---|---|
| Python reference | Python frontend and llvmlite code generator | Reference behavior and performance |
| Adapter (`SIGIL_NATIVE_FRONTEND`) | Sigil lexer, parser and analyzer, Python CLI and llvmlite code generator | AST and semantic packet compatibility |
| Standalone executable | Sigil driver, frontend and LLVM code generator, linked with LLVM and the C runtime | Native compilation and execution |

The adapter converts semantic packets back into the Python objects expected by
the reference backend. A diagnostic from that conversion can occur even when
the standalone compiler builds the same program. Conversely, adapter success
does not exercise native LLVM lowering. Run the standalone executable to check
object emission, linking and execution.

The adapter does not carry contracts (`requires`, `ensures`, `invariant`,
`decreases`) or refinement types to the reference backend. `sigil check`
accepts them; building, running and testing such a program fails, because the
result would miss its checks. Use the reference compiler or the standalone
executable.

`SIGIL_NATIVE_CODEGEN` selects the executable for native test fixtures. Setting
it alongside `SIGIL_NATIVE_FRONTEND` enables both kinds of tests in one pytest
run. The Python CLI still uses its own backend in that run.

The Sigil compiler sources live under `src/compiler/sigil`, with separate directories
for the lexer, parser, analyzer, code generator and driver. Folders below them group the
modules by domain. A folder with numbered `.sl.inc` fragments is one module: the bootstrap
joins the fragments, in the order of their file names, in a temporary build workspace. Every
module goes into that one folder, so module names are unique and imports name no folder.

Tests of the internals of the compiler are in `tests/compiler/*_test.sl`. They import the
modules by name, so they run from a prepared copy of the sources:

```sh
bin/sigil run tools/compiler_tests.sl -- /tmp/new-folder
bin/sigil test /tmp/new-folder --link-lib crypto --link-lib uv
```

A test target that imports the whole compiler is slow to build: about 80 seconds and
1.5 GB of memory on an x86-64 workstation, against 190 seconds and 2 GB for an optimized
build of the compiler.

Both preparers also generate `version_info.sl` for `sigil --version` from the
version in `pyproject.toml` and the `SIGIL_SOURCE_REVISION` environment
variable. See the [bootstrap README](../../src/compiler/bootstrap/README.md)
for how the build scripts set it. The Python reference has no `--version`.

Stage 0 joins the fragments in `src/frontend/build.py`. A native rebuild
uses `src/compiler/bootstrap/prepare_sources.sl` for the same job. The test
`test_the_stage_zero_reference_accepts_the_native_sources` checks whether
the reference compiler accepts the assembled source.

The test suite for the native CLI disables the Python lexer, parser, semantic
analyzer, and graph analyzer. It covers module imports, JSON diagnostics, and
program and test execution through LLVM. The complete self-hosting migration is tracked in
[Forgejo #466](https://git.rdenadai.dev/rdenadai/sigil/issues/466).

The executable also has a standalone check command for source files with local
and standard imports. Its module root is the entry file's directory. This
command uses the Sigil frontend directly and creates no build artifacts.

```sh
build/sigil-frontend check docs/examples/01-basics/02-variables.sl
build/sigil-frontend check --format=json docs/examples/01-basics/02-variables.sl
```

Text mode writes diagnostics to stderr and exits 1 on a source error. JSON
mode writes the `sigilc.diagnostics/1` envelope to stdout and exits 0 after
checking the source, including when the envelope contains errors. Full
diagnostic parity and solver verification are tracked in #466.

## Final goal for the self-hosted compiler

The lexer, parser, analyzer and code generator are written entirely in Sigil and
live in separate directories under `src/compiler/sigil`. They compile together
into one executable. The normal compile path passes the source, syntax tree and
semantic metadata between stages in memory. The code generator calls the LLVM C
API in the same process to verify and optimize each module and emit the target
object. The existing Sigil runtime and platform linker turn the objects into
programs.

The versioned Python compiler (stage 0) builds the first native compiler
(stage 1). Stage 1 then builds a second native compiler (stage 2) from the same
source. The distributed compiler uses the native pipeline by default and runs
without Python or llvmlite. The bootstrap remains reproducible.

### Verify the self-build

```sh
uv run python -m src.frontend.build --self-host \
    --llvm-library /path/to/libLLVM.so build/sigil-stage-two
SIGIL_NATIVE_FRONTEND="$PWD/build/sigil-stage-two" \
    SIGIL_NATIVE_CODEGEN="$PWD/build/sigil-stage-two" uv run pytest tests/frontend -q
```

The bootstrap prepares one source snapshot, builds stage 1 with Python, and
asks stage 1 to emit the stage 2 object using LLVM in process. It links stage 2
with the C runtime and asks it to compile the same snapshot again. Both native
invocations use an empty `PATH`. The command installs stage 2 at the output path
after the stage 2 and stage 3 objects match byte for byte. Stage 1 is not optimized, because
Python does not finish optimizing these sources. The native object commands optimize
their output, so stage 2 is.

A compatible native seed can rebuild the compiler and its C runtime using
Linux tools and LLVM 21. The rebuild compiles the source preparer in Sigil and
checks that both compilers emit identical objects. Follow the native bootstrap
instructions for the runtime headers and exact commands.
[Native bootstrap](../../src/compiler/bootstrap/README.md)

### Build and run executables

On Linux x86-64, bootstrap with `--with-runtime` to package the C runtime
archive beside the compiler. The [compiler itself](../../src/compiler/bootstrap/README.md#host-requirements)
loads LLVM 21, libuv 1 and OpenSSL 3 libcrypto at startup.
The bootstrap needs the development packages for
libuv, OpenSSL, SQLite and zlib to build the complete archive. For executables
and shared libraries, the compiler reads the ELF object’s symbols through the
LLVM C API and selects the runtime libraries before calling `cc`. This also
applies to cached objects. For example, a plain integer program needs none of
those four libraries at link time, while SQLite also pulls in libuv. Additional
libraries requested with `--link-lib` are always passed through.

Each `cc` or `ar` invocation has a 600-second timeout. A timeout returns status
124 and reports the command on stderr. Failed builds leave the previous
published program in place. This timeout does not limit the program launched
by `sigil run`.

```sh
uv run python -m src.frontend.build --self-host --with-runtime \
    --llvm-library /path/to/libLLVM.so build/sigil-native
build/sigil-native build --optimize example.sl
build/sigil-native run example.sl -- 'example argument'
```

The compiler performs source loading, analysis and LLVM object emission in its
own process. `build` places the executable in the source file's `build` directory
by default. `run` publishes the executable in the same place and runs a private
copy so concurrent builds cannot change which program executes. It inherits
the terminal and returns the program's exit status. A script can also be run
directly with `sigil tool.sl -- arg` or `sigil ./tool`. An existing command name
takes precedence over a script with the same name. An output path that would
replace the source or a symbolic link is rejected.
Both accept `--build-dir`, `--link-search`, `--link-lib` and `--link-arg`.
Set `SIGIL_RUNTIME_ARCHIVE` to use a runtime archive installed elsewhere.
The driver also builds C libraries and headers from `export extern 'C'` definitions.

```sh
build/sigil-native build --emit=staticlib --emit=shared --emit=header library.sl
```

Static and shared libraries use `libNAME.a` and `libNAME.so`. The generated
`NAME.h` declares the C symbols, including aliases declared with `as`. This path
supports C scalar types, `cstring`, typed pointers, `None`, and records with
explicit `@repr(C)` layouts. The native backend can pass named functions and
non-capturing lambdas as callbacks to imported C functions. Exported functions
must be effect-pure. Library state is initialized on the first call from C.

The legacy `sigilc` command writes `NAME_tokens.txt` and `NAME_ast.txt` for a
successful build or run. These human-readable dumps use native token and node
names. Their debug text differs from the Python dataclass representation.
Use `sigilc --check --format=json` for machine-readable diagnostics.
`sigilc --test` retains the test executable and its intermediate files.

A syntax error keeps the native layout, the message with `--> file:line:column`, and
not the reference text `Error: ParserError: ... [Type: X] [Value: Y]`. This
difference is intended: the exit status agrees, and the native layout is easier to
read.

### Build for another target

The compiler can build for a target other than the machine that runs it. The
`--target` option names the target as an LLVM triple:

```sh
build/sigil-native build --target aarch64-linux-gnu example.sl
```

Only the targets of Linux are supported: the driver of the compiler links
the programs of Linux only, and a target of another system is refused before
anything is written.

The compiler registers the family of processors of the triple in LLVM, emits
the object for that target and links it with the C compiler of the target.
The runtime archive of the target must be the one of that architecture: the
driver asks for `SIGIL_RUNTIME_ARCHIVE` when the family of the target differs
from the family of the machine that runs the compiler.
A target of the same family whose environment is neither empty nor `gnu...`,
such as `x86_64-unknown-linux-musl`, is refused unless both `SIGIL_TARGET_CC`
and `SIGIL_RUNTIME_ARCHIVE` are set.

The runtime of another target is built by the same script with the C compiler
of that target:

```sh
CC=aarch64-linux-gnu-gcc AR=aarch64-linux-gnu-ar \
    SIGIL_RUNTIME_CFLAGS=-I/usr/include/aarch64-linux-gnu \
    bash src/compiler/bootstrap/build-runtime.sh "$PWD" build/sigil-native.runtime.a
```

The C flags name the headers of the target, because the headers of OpenSSL
carry the configuration of the architecture. The name is the one of the project,
so a shell that exports `CFLAGS` for its own builds does not change the runtime
of Sigil. The environment names the C compiler and the archiver of the target
when the triple cannot say which one to use: `SIGIL_TARGET_CC` and
`SIGIL_TARGET_AR`.

Every platform the compiler knows lives in one place.
`src/compiler/sigil/driver/native/target_platform.sl` answers the family of a triple,
the C compiler and the archiver of the target. The LLVM side keeps one branch
per family of processors in `codegen_llvm.sl`, and the runtime keeps the code
of each platform in `src/runtime/platform`. A new platform is a new family in
the adapter, a new branch for that family in LLVM and the sources of the
platform in the runtime.

The library of LLVM carries the backends it was built with. The C side of the
platform asks the loader for the backend of the family and calls it through
the pointer it finds, so the compiler links against a library without that
backend and says so instead of failing in the middle of a build.

### Test and manage projects with the native CLI

The standalone CLI reads package manifests and lockfiles. It offers `new`,
`fetch`, `add`, `remove`, `update`, `tree` and `publish` for supported project
and registry configurations. Use `fetch --locked` to require the existing
resolution. For Git dependencies, the native CLI accepts the same
`user@host:path` spelling as the reference. It requires a host in `ssh://`
and `https://` addresses, including when the Python manifest reader accepts
an empty host. Use an absolute path or `file:///path` for a local repository.

Each native Git operation and the entire test subprocess of `publish --test`
have a 600-second deadline. If the deadline expires or the monotonic clock
fails, the driver stops the process group and waits for the child. Publication
requires a successful test exit. The test subprocess reads from the null
device and reports results on the caller's output streams. Both commands
discard repository-local Git overrides and disable terminal Git prompts.
They retain user configuration and authentication helpers. Only run
`publish --test` on trusted code, as tests run with the caller's permissions.

The native runner discovers test files and supports property
generators with a fixed seed, shrinking and replay of saved failures. Generators
for supported nominal refinements check the original predicates before passing
a sample into the property.

```sh
build/sigil-native fetch --locked path/to/project
build/sigil-native test --seed 466 --cases 25 tests/properties/text_test.sl
build/sigil-native test --filter 'split then join' --format=json tests/properties/text_test.sl
```

Coverage of package, test runner and program behavior is tracked in #466.

### Choose the smallest migration check

During development, reproduce the changed behavior with a single input or
pytest case. Include a nearby valid case when fixing a rejection. For example,
to compare parser errors, spans and recovery advice with the reference, run

```sh
SIGIL_NATIVE_FRONTEND="$PWD/build/installed/sigil" \
    uv run pytest -xq tests/frontend/test_native_syntax_parity.py::test_parser_diagnostics_keep_spans_and_help
```

The parser adapter reads packets from both the original bootstrap executable
(`sigil-native-parse/1`) and the current driver (`sigil-native-parse/2`).
Version 2 carries source flags, lexer error kinds and parser advice. Use the
current driver when testing these fields.

Run broader comparisons when preparing a batch for Forgejo. Follow the
[repository checks](../../AGENTS.md) for the full suite on the final diff.
Record the compiler revision for each comparison. A targeted rerun does
not replace the paired measurements required for promotion.

### Reproduce the native cutover checks

For an installed compiler, select its executable and the adjacent runtime
archive. The following checks cover both successful and failing inputs.

```sh
compiler="$PWD/build/installed/sigil"
SIGIL_NATIVE_FRONTEND="$compiler" SIGIL_NATIVE_CODEGEN="$compiler" \
    SIGIL_RUNTIME_ARCHIVE="$compiler.runtime.a" \
    uv run pytest -q -rs tests/frontend/test_native_{type_depth,call_depth,loop_proofs,linker_tools,property_replay}.py
```

Use Bash for brace expansion and put Z3 on the path for the proof checks.
The deep-call cases check execution in both build modes. The parser and
analyzer tests exercise the tree limit separately. The iterative path
covers direct monomorphic calls through the first argument. Generic and
mixed calls can still reach a lower recursion limit.

The loop checks cover scalar assignments, invariants, breaks, continues
and integer measures. A summary containing `only if they end` establishes
the result conditional on termination. A failed induction step can show
a hypothetical state allowed by the invariant. Reproduce it before treating
it as an input that fails at runtime. An implicit strict build still reports
proof failures and omits the summary.

### Audit runnable examples with Sigil

Run from the repository root with a standalone compiler and its runtime
archive. The runner checks the shared Python fixture for expected exit codes
and output, then compares each normal build with an optimized build. For
reserved syntax examples, it compares diagnostic stages, codes, messages
and spans with the reference compiler's results.

```sh
compiler=/absolute/path/to/sigil
"$compiler" build --optimize --build-dir build/audit-tools tests/e2e/run_examples.sl
build/audit-tools/run_examples "$compiler" build/example-audit
```

Pass a path substring as the third argument to select a group of examples.
The command exits with a failure after reporting all mismatches. During the
migration, the failing examples are tracked in #466.

### Compare the standalone compiler with the reference

For a pinned release, use the [paired suite runner](../../tests/benchmarks/native/README.md#compare-the-same-pytest-selection)
to retain per-case results, direct compiler invocations, timings and peak RSS.

Use the same checkout, LLVM, worker count and filters for both runs. Set
`compiler` to the absolute path of the installed stage 2 executable. The
following example covers end-to-end programs, packages and public commands. The Python test
runner remains available in both runs.

```sh
compiler="$PWD/build/installed/sigil"
test -x "$compiler" && test -s "$compiler.runtime.asan.a" || exit 1
unset SIGIL_NATIVE_FRONTEND SIGIL_NATIVE_CODEGEN SIGIL_STANDALONE_E2E SIGIL_STANDALONE_EXAMPLES
unset SIGIL_STANDALONE_PACKAGES SIGIL_RUNTIME_ARCHIVE SIGIL_SANITIZED_RUNTIME_ARCHIVE
uv run pytest tests/e2e tests/packages tests/cli tests/formatter tests/linter -n 2 -m 'not performance' --junitxml=build/reference.xml
SIGIL_STANDALONE_E2E="$compiler" SIGIL_STANDALONE_PACKAGES="$compiler" \
    SIGIL_SANITIZED_RUNTIME_ARCHIVE="$compiler.runtime.asan.a" \
    uv run pytest tests/e2e tests/packages tests/cli tests/formatter tests/linter -n 2 -m 'not performance' --junitxml=build/standalone.xml
```

The two variables route the end-to-end compiler helper, runnable examples,
direct CLI invocations that use `compiler_command` or `public_command` and the package command
helper to the native executable. `SIGIL_STANDALONE_EXAMPLES` can select a
different executable for examples alone. Leave it unset for a matched run. Tests that call Python APIs directly still
exercise those APIs. Inspect the collected cases and skips as well as failures.
Run the [isolated bootstrap](../../src/compiler/bootstrap/README.md#validate-a-distribution-without-python)
separately to verify the installed toolchain in an environment without Python.

For negative programs compare the same command on both sides. Record
acceptance, exact diagnostics and missing implementations separately.
A successful JSON check can contain errors. A build can evaluate additional
compile-time conditions. Keep those results separate from the check comparison.
Report a rerun of earlier failures as a subset until the complete selection
has run again on the same compiler revision.

#### Reproduce known differences from the reference

The following checks use the same stage 2 binary as the comparison above.
Pin both revisions and retain earlier results when fixing a reference bug.

```sh
uv run pytest tests/comptime/test_check.py::test_deferred_constant_still_tracks_alias_writes \
    tests/comptime/test_names.py::test_the_names_of_the_function_around_an_expression \
    tests/comptime/test_evaluation.py::test_a_collection_that_the_program_changes_is_not_known
SIGIL_NATIVE_CODEGEN="$compiler" SIGIL_NATIVE_FRONTEND="$compiler" \
    SIGIL_STANDALONE_E2E="$compiler" SIGIL_SANITIZED_RUNTIME_ARCHIVE="$compiler.runtime.asan.a" \
    uv run pytest -m e2e tests/frontend/test_native_associated_purity.py \
    tests/frontend/test_native_generic_purity.py tests/frontend/test_native_bound_inference.py \
    tests/frontend/test_native_comptime_check.py::test_native_build_reads_only_unchanged_constant_collections \
    tests/e2e/test_native_pure_comptime.py
```

To reproduce a diagnostic directly, save the generated source from the test
as `main.sl`. With the adapter variables unset, compare
`uv run sigilc --check --format=json main.sl` with
`"$compiler" check --format=json main.sl`. Then compare
`uv run sigilc --build-dir build/reference main.sl` with
`"$compiler" build --build-dir build/native main.sl`.

The Python checker previously reported E0393 when the pure lambda in
`ap(lambda n: int64 => n + 1, n)` shadows the enclosing constant `n`.
Both checkers now validate the callback and both builds produce `4`.
Replacing the body with a call that prints gives
E0405 in both compilers.

For both `comptime [1, 2]` and `comptime ![1, 2]`, a write through an alias
changes the contents of `SHARED`. Earlier cold Python checks missed the
write while deferring the initializer. Both checkers now track the read
and report E0405 even without a build cache. Replacing the write with a
read lets the program print `2`.

Two purity checks need the concrete receiver even when the call goes
through a wrapper or a base class.

- **Associated types.** When two sources declare an associated `Item`,
  both checkers accept the integer source and report E0393 for
  `Loud.to_string` on the source whose implementation changes module state.
  Earlier Python checks reported `?.to_string` for both sources. Check
  agreement does not imply build agreement. The native integer examples
  print `1` with and without forwarding. The reference backend still
  reports `Unsupported LLVM type: Item` during specialization.
- **Generic overrides.** Both compilers check the concrete override at
  the conversion of `Box[T]` to `Base`. The `Good.show` example prints
  `1`. The `Bad.show` example produces one E0393 at construction.
  Earlier Python checks repeated the obligation after losing `T`, which
  rejected the valid program and duplicated the error for the invalid one.
  Method type arguments still need their own checks at the call site.

For `Source[E] & Sink[E]`, both compilers infer the shared type in either
order, report E0304 on conflicting implementations and report E0373 when
neither supplies evidence. Earlier Python revisions stopped at E0373 even
when both bounds determined `string`. The negative example in
`tests/analyzer/test_bound_inference.py` now reaches the incompatible
assignment of `Option[string]` to `Option[bool]` (E0300) in both compilers.

[SEP-007](../proposals/007-functions.md) applies the same rule to writes
through `++`, `--` and other assignments. A captured scalar or junction
binding is read-only (E0366). Both compilers allow a local copy or a mutable
field of a captured object. Run the postfix cases in
`tests/e2e/test_native_unary_ternary.py` and
`tests/e2e/junctions/test_operators.py` with both compilers. A frozen oracle
from before this correction still accepts the old `return size++` example.

### Check compile-time evaluation in the standalone executable

On Linux x86-64 the native analyzer forks a child for each explicit
`comptime` expression, including probes used to resolve declaration types.
A signature probe has its own budget and can defer an answer. A build must
evaluate the expression or report a diagnostic. The evaluator still walks the
typed source. Reproducing the Python compiler's LLVM evaluation semantics is a
separate parity check.

The child inherits the environment by copy-on-write. It limits additional
address space to 256 MiB, the stack to 8 MiB and wall time to 600 seconds.
The parent keeps the remaining processor time for the module. The evaluator
checks it before accepting a value. A second timer stops calls that fail to
return control to the evaluator. The child checks the size and nesting of the
result before sending it back. The parent reads the value only after a normal
exit and reports a failed evaluation at the source expression.

Exercise both rejection and successful code generation with the same binary.

```sh
export SIGIL_NATIVE_FRONTEND="$compiler" SIGIL_NATIVE_CODEGEN="$compiler"
uv run pytest tests/frontend/test_native_comptime_limits.py tests/frontend/test_native_comptime_stack.py
SIGIL_STANDALONE_E2E="$compiler" SIGIL_SANITIZED_RUNTIME_ARCHIVE="$compiler.runtime.asan.a" \
    uv run pytest tests/e2e/test_comptime_aggregates.py
```

The boundary test links and runs a program that returns a list of 1,048,576
`int8` values from compile-time evaluation. It checks the length and both
endpoints. A separate test requires E0409 for one more element. Checking
only the invalid program misses regressions in object emission.

### Completion criteria

- Match the reference compiler for tokens, ASTs, diagnostic messages and source
  positions, type checking, module and package resolution, CLI behavior, and
  the behavior of generated programs. Run successful and failing cases with
  the Python frontend and code generator disabled on the native path.
- Complete a self-build and compare the second compiler with the first on the
  same corpus and bootstrap sources. Record reproducible behavior and compiler
  equivalence before changing the default.
- Use the full Python regression suite as the shared workload for parity,
  elapsed time and peak RSS. Before switching the default, run the same pinned
  suite revision against the Python reference and stage 2 with identical worker
  counts and test selections, including invalid programs. The Python test
  runner invokes the standalone stage 2 executable for the native run. Verify
  that it exercises the Sigil pipeline through object emission on successful
  builds and returns the expected diagnostics for failures. Record the suite
  and compiler revisions, pass and fail counts, wall time and peak RSS for both
  runs in Forgejo #466.
- Compare matched invocations with the same source input, target, LLVM version
  and optimization settings. Record wall time by compiler phase through object
  emission, link time, generated-program runtime and peak RSS for the compiler
  and generated programs. Use these measurements to locate improvements and
  regressions in the full-suite results.
- Keep the Python suite as the shared parity and performance baseline.
  The later test rewrite follows SEPs 122 and 123 independently of compiler
  promotion, as described in [SEP-099](../proposals/099-self-hosted-toolchain.md).

### Experimental native object emission

Build the driver against the LLVM shared library for x86-64. Give its
`emit-object` command a destination path and pass the Sigil source on standard input.

```sh
uv run python -m src.frontend.build --llvm-library /path/to/libLLVM.so build/sigil-native
build/sigil-native emit-object build/example.o < example.sl
build/sigil-native compile-object example.sl build/example.o
```

The experimental backend specializes top-level generic functions on demand,
including calls across modules and recursive calls with the same types.
Generic class instances have a concrete field layout and method table, including
single inheritance, constructors, and default arguments.
Static fields use module storage. Literal initializers run before the first
module statement. Fields with written array types and other initializers run
at the class declaration.
Scripts with executable top-level statements can use the same module
initializers as programs with an explicit `main`.
It also covers scalar functions, checked integer operations,
floating-point arithmetic, control flow, strings and string interpolation. It
also supports records with explicit field values, including concrete
specializations of generic records. It supports `Option` and `Result` values,
`??`, ternaries, and `try` with the same error type as the enclosing function. Fixed-arity C imports and typed pointer operations use the C ABI.
Lists use the existing runtime for storage, element ownership and indexed
operations. List elements can hold other lists, and record fields take frozen
copies of lists. A `for` loop can use a list, a range expression, or a direct
call to `range`.
Both object commands resolve local `.sl` modules and standard modules, including
aliases and transitive imports. The bootstrap embeds the standard sources and
prelude in the executable, so a project's `std` directory cannot replace them.
Standard module code generation is available for the operations covered by the
native backend. Both commands emit an object that links with the existing Sigil C
runtime. Use `SIGIL_NATIVE_CODEGEN` to run the native codegen tests against the
resulting compiler executable. The same executable also offers the experimental
frontend commands described above.
