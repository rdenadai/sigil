# Sigil

<p align="center">
    <img src="https://git.rdenadai.dev/rdenadai/sigil/raw/branch/main/static/flogo.png" alt="Sigil programming language logo" width="200"/>
</p>

<p align="center">
    <em>A modern programming language.</em>
</p>

---

> [!WARNING]
> Sigil is a work in progress and is not yet stable. It is under active development, and breaking changes are expected.

Sigil is a statically typed language that compiles to native code through LLVM.
It reads like Python: blocks are indented, and most types are inferred.

```sigil
record Reading:
    sensor: string
    celsius: int32

fn validate(reading: Reading) -> Result[Reading, string]:
    if reading.celsius < -40 or reading.celsius > 85:
        return Err(`{reading.sensor}: {reading.celsius} C is out of range`)
    return Ok(reading)

fn main() -> None:
    let readings = [
        Reading { sensor: 'roof', celsius: 29 },
        Reading { sensor: 'freezer', celsius: 120 },
    ]
    for reading in readings:
        match validate(reading):
            Ok(valid) => print(`{valid.sensor}: {valid.celsius} C`)
            Err(reason) => print(reason)
```

```text
roof: 29 C
freezer: 120 C is out of range
```

Pipelines are lazy, and do only the work that the result needs. This one prints
`[84, 93]`:

```sigil
fn main() -> Result[None, PipelineError]:
    let hot = try (
        [22, 29, 28, 34]
        |> filter(lambda celsius => celsius > 28)
        |> transform(lambda celsius => celsius * 9 // 5 + 32)
        |> to_list()
    )
    print(hot)
    return Ok(None)
```

Async Tasks wait at the same time. This program takes 300 ms, not 500:

```sigil
import std.files.io as io
from std.files.io import IoError

async fn brew(name: string, ms: int64) -> Result[string, IoError]:
    try await io.sleep(ms)
    return Ok(`{name} is ready`)

async fn main() -> Result[None, IoError]:
    let tea = spawn(brew('tea', 300))
    let toast = spawn(brew('toast', 200))
    print(try await tea)
    print(try await toast)
    return Ok(None)
```

There is more: [protocols](docs/lang/03-advanced/02-protocols.md),
[algebraic effects](docs/lang/04-expert/01-effects.md),
[generators](docs/lang/04-expert/08-generators.md),
[C functions](docs/lang/04-expert/09-c-ffi.md), and
[tests](docs/lang/02-intermediate/09-testing.md) built into the language.

## Start Here

- **[Getting started](docs/lang/getting-started.md)**: install Sigil, run a
  program, and make a project with a test.
- **[Language guide](docs/lang/README.md)**: every feature, from the basics up.
- **[Temperature monitor](docs/lang/temperature-monitor.md)**: a tutorial in
  three runnable stages.
- **[Examples](docs/examples/README.md)**: complete programs for each feature.
- **[Proposals](docs/proposals/README.md)**: the design of each feature, and of
  those still to come.

## Install

You need Python 3.13 or later, [uv](https://docs.astral.sh/uv/),
[LLVM](https://releases.llvm.org/) 20 or later with `llc` and `opt` on your
`PATH`, and a C compiler: `cc`, or `clang` on macOS. Programs with `async` code
also need libuv, those with `std.files.gzip` or `std.files.archive` need zlib, those with `std.data.sqlite` need libuv and SQLite,
and those with TLS or passwords need OpenSSL 3.

```sh
git clone https://git.rdenadai.dev/rdenadai/sigil.git
export PATH="$PWD/sigil/bin:$PATH"
sigil run sigil/docs/examples/01-basics/02-variables.sl
```

### Try the native compiler

On Linux x86-64, install a [verified native bundle](src/compiler/bootstrap/README.md)
in the checkout. Use the archive path, SHA-256 and revision provided by a trusted
build. The compiler requires LLVM 20 or 21, libuv 1 and OpenSSL 3 libcrypto.
The platform C compiler and linker build executables.

```sh
mkdir -p build
bash src/compiler/bootstrap/install-bundle.sh "$archive" "$digest" "$revision" "$PWD/build/installed"
bin/sigil run docs/examples/01-basics/02-variables.sl
bin/sigilc --check --format=json docs/examples/01-basics/02-variables.sl
```

Both launchers use this installation without Python. To try another version,
set `SIGIL_TOOLCHAIN` to its absolute directory. Unset it to select the
checkout installation again. An incomplete installation or invalid override
exits with an error. During the [migration](docs/development/native-frontend.md),
a checkout without either selection still uses the Python reference.

## Commands

```sh
sigil run main.sl           # compile and run
sigil build main.sl         # compile to build/main
sigil check main.sl         # report errors only
sigil test .                # run the tests of a folder
sigil fmt                   # format the files of this folder
sigil lint                  # find unused names and dead code
sigil new app               # create a project
```

[`bin/sigil`](bin/sigil) and [`bin/sigilc`](bin/sigilc) run the compiler of this
checkout from any folder. `sigilc` is the older entry point, which the VS Code
extension calls. [Tools](docs/lang/tools/README.md) describes every command and
flag, and [Packages](docs/lang/02-intermediate/10-packages.md) the dependencies in
`sigil.toml`.

## Architecture

The compiler is written in Python and generates LLVM IR. A small C runtime in
[`src/runtime/`](src/runtime/) is linked into each program.

```text
source.sl -> Lexer -> Parser -> Analyzer -> Code generator -> LLVM IR
                                                                 |
              executable <- C compiler <- object file <- llc <- opt (optional)
```

| Stage | Folder | Work |
|---|---|---|
| Lexer | `src/lexer/` | turns the text into tokens, and indentation into blocks |
| Parser | `src/parser/` | builds the syntax tree; the [grammar](src/parser/sigil.ebnf) is normative |
| Analyzer | `src/analyzer/` | resolves names and checks types |
| Code generator | `src/codegen/` | writes LLVM IR |
| Backend | `src/main.py` | runs `opt`, `llc`, and the C compiler |

[`AGENTS.md`](AGENTS.md) has the conventions and test commands for changes to
the compiler.
