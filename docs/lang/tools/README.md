# Tools

`sigil` compiles, runs, checks, tests, and formats programs, and manages
packages.

| To | Command |
|---|---|
| Run a program | [`sigil run main.sl`](#sigil-run) |
| Compile it | [`sigil build main.sl`](#sigil-build) |
| Find errors without compiling | [`sigil check main.sl`](#sigil-check) |
| Run tests | [`sigil test .`](#sigil-test) |
| Format files | [`sigil fmt`](#sigil-fmt) |
| Find unused names and dead code | [`sigil lint`](#sigil-lint) |
| Start a project | [`sigil new app`](#sigil-new) |
| Manage dependencies | [`sigil add`, `remove`, `fetch`, `update`, `tree`](#dependencies) |
| Publish a package | [`sigil publish`](#sigil-publish) |

`sigil <command> --help` prints the options of a command, and `sigil --version` prints the version, the commit and
the LLVM version of the compiler. More about the tools:

- [Reading compiler errors](errors.md)
- [Formatting](formatting.md)
- [Linting](linting.md)

## `sigil run`

```sh
sigil run main.sl            # compile and run
sigil main.sl                # the same
sigil run main.sl Ana -v     # Ana and -v go to the program
```

Options go before the file, and everything after the file goes to the program. A
single `--` right after the file is dropped.

A file needs `fn main()` or [top-level statements](../01-basics/07-functions.md#a-script-without-main).
Otherwise `run` and `build` print that it has nothing to run, and exit 1.

`sigil run` exits with the status of the program, or with 128 + N when signal N
ends it, as a shell does.

A file that starts with `#!/usr/bin/env sigil` is a script. Make it executable and
start it by its name, which needs no `.sl`.

It takes the [build options](#build-options). With `--target TRIPLE` it builds
for another target, as `sigil build` does.

## `sigil build`

```sh
sigil build main.sl          # writes build/main
```

`--emit` chooses what to write, and can be repeated:

| Value | Writes |
|---|---|
| `exe` | a program; the default |
| `staticlib` | `lib<name>.a`, for C programs |
| `shared` | `lib<name>.so`, or `.dylib` on macOS |
| `header` | `<name>.h`, which declares the exports |

See [Export a function to C](../04-expert/09-c-ffi.md#export-a-function-to-c). It
also takes the [build options](#build-options), and `--verify` as `sigil check` does.

`--target TRIPLE` builds for another target, such as `aarch64-linux-gnu`. The
compiler emits the object of that target and links it with the C compiler of
that target; the runtime of that target comes from `SIGIL_RUNTIME_ARCHIVE`.
Only the targets of Linux are supported so far.
`--verify=remove` also leaves out the checks that are proven;
see [Remove proven checks](../04-expert/17-static-verification.md#remove-proven-checks).

## `sigil check`

```sh
sigil check main.sl
sigil check --format=json main.sl
```

Checks syntax and types. It writes nothing, needs no LLVM, and exits 1 when it
finds an error. With `--format=json` it prints one object for editors and exits 0,
also when it finds errors; see [Errors for tools](errors.md#errors-for-tools).

`--verify` also tries to prove contracts and refinement types with the solver z3 or cvc5, and
warns about what it cannot prove. See
[Static verification](../04-expert/17-static-verification.md).

## `sigil test`

```sh
sigil test math_test.sl
sigil test .                 # every file with tests in this folder
```

| Option | Effect |
|---|---|
| `--filter TEXT` | run only the tests whose name contains the text |
| `--fail-fast` | stop after the first failure |
| `--jobs N` | run up to N tests at the same time; 0 for one for each CPU (default 1) |
| `--no-capture` | show the output of passing tests too |
| `--format=json` | print the results as one JSON object |
| `--cases N` | run each [property test](../02-intermediate/09-testing.md#property-tests) with N cases (default 100) |
| `--seed S` | make the same cases as an earlier run with this seed (default: random, and printed) |
| `--max-shrinks N` | try at most N simpler cases for each failure (default 1000) |
| `--sanitize=address` | on Linux, fail a test with a [memory error of C code](../02-intermediate/09-testing.md#memory-errors-of-c-code) |
| `--verify` | also let the solver z3 look for arguments that make a property test fail |

It exits 1 when a test fails. It also takes the [build options](#build-options),
without `--verbose`. See [Testing](../02-intermediate/09-testing.md).

## `sigil fmt`

```sh
sigil fmt                    # format every file of this folder
sigil fmt --check src/       # for CI: exit 1 if a file would change
```

`--check` and `--diff` write nothing. `--stdin` formats standard input, and
`--format=json` prints its errors for editors. See [Formatting](formatting.md).

## `sigil lint`

```sh
sigil lint
sigil lint --fix main.sl
```

`--fix` removes unused names from imports, and `--format=json` prints the findings
for editors. See [Linting](linting.md).

## `sigil new`

```sh
sigil new app
```

Makes the folder `app` with a `sigil.toml`, a `main.sl`, and a `.gitignore`.

A folder with a `sigil.toml` is a project. The compiler looks for the nearest one
above the file it compiles, and resolves imports from there. So
`tests/util_test.sl` imports `lib.util` in the same way as `app/main.sl`. Without a
`sigil.toml`, imports start from the folder of the file.

## Dependencies

`sigil.toml` lists the packages that a project uses, and `sigil.lock` their exact
versions. `build`, `run`, and `test` fetch what is missing.

| Command | Does |
|---|---|
| `sigil add NAME` | adds a package and fetches it |
| `sigil remove NAME` | removes a package from `sigil.toml` |
| `sigil fetch [FOLDER]` | fetches what `sigil.lock` names; with `--locked`, fails when the file needs a change |
| `sigil update [NAME...]` | picks new versions; `--target FOLDER` names the project |
| `sigil tree [FOLDER]` | prints the packages and where they come from |

A script can take the place of the folder. In a
[workspace](../02-intermediate/10-packages.md#workspaces), the commands work on the
lock file of the whole workspace.

`sigil add` takes the package from the default registry, or from one of these:

| Option | Source |
|---|---|
| `--path FOLDER` | a local folder |
| `--git URL` | a git repository, at its `--tag`, its `--rev`, or the newest `--version` in a range; `--folder` says where in the repository the package is |
| `--registry NAME` | a registry that `sigil.toml` names, with `--version` |

See [Packages](../02-intermediate/10-packages.md).

## `sigil publish`

```sh
sigil publish --index ../sigil-index
```

Adds the tagged version of a project to a registry index. `--index` takes a clone
of the index or the name of a registry, `--git URL` the address of the package when
it is not the `origin` remote, and `--test` runs the tests first. `--yank VERSION`
withdraws a published version, and `--unyank VERSION` offers it again. See
[Publishing](../02-intermediate/10-packages.md#publishing).

## Build options

`run`, `build`, and `test` share these:

| Option | Effect |
|---|---|
| `--build-dir FOLDER` | write the build files there; a relative path starts at the folder of the source file. Default: `build` |
| `--link-lib NAME` | link the C library `NAME` |
| `--link-search FOLDER` | look for C libraries there |
| `--link-arg=ARG` | pass `ARG` to the linker, or a C file to compile with the program; keep the `=` when it starts with `-` |
| `--optimize` | optimize with LLVM at `-O3`, and the C runtime at `-O2` (experimental); the first build takes longer |
| `--verbose` | print the tokens, the syntax tree, the analysis, and the LLVM IR; not for `test` |

The three `--link` options can be repeated. The build folder holds the program,
its LLVM IR (`main.ll`, and `main_opt.ll` with `--optimize`), and what later
builds reuse: the compiled C runtime, and the object files of programs that did not
change. A build of an unchanged program only parses and links. Delete the folder to
start again from nothing.

## `sigilc`

`sigilc` is the older command, which the VS Code extension calls. Its flags stay
stable; use `sigil` for everything else.

| `sigilc` | `sigil` |
|---|---|
| `sigilc main.sl` | `sigil build main.sl` |
| `sigilc main.sl --run -- Ana` | `sigil run main.sl Ana` |
| `sigilc main.sl --check --format=json` | `sigil check --format=json main.sl` |
| `sigilc --test .` | `sigil test .` |

- `--run` stops the program after 10 seconds, and needs the `--` before arguments.
- `--test` takes `--filter`, `--fail-fast`, `--no-capture`, `--format=json`,
  `--cases`, `--seed`, `--max-shrinks`, and `--sanitize=address`.
- `--emit`, `--build-dir`, `--link-lib`, `--link-search`, `--link-arg`,
  `--optimize` (or `--optm`), `--verify`, `--verify=remove`, and `--verbose` work as above.
- The file must end in `.sl`.

[Language guide](../README.md)

Designed in: [SEP-037: Built-in Test Runner](../../proposals/037-test-runner.md), [SEP-039: Package Manager and Single-File Scripts](../../proposals/039-package-manager.md), [SEP-099: Self-hosted toolchain](../../proposals/099-self-hosted-toolchain.md).
