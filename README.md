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

The compiler runs on Linux x86-64. You need Git, curl, binutils, a C compiler
(`cc`), and the shared libraries of [LLVM](https://releases.llvm.org/) 21 or 20, libuv 1
and OpenSSL 3. Programs with `std.files.gzip` or `std.files.archive` also need
zlib, and those with `std.data.sqlite` need SQLite.

```sh
git clone https://git.rdenadai.dev/rdenadai/sigil.git
bash sigil/src/compiler/bootstrap/fetch-release.sh
export PATH="$PWD/sigil/bin:$PATH"
sigil run sigil/docs/examples/01-basics/02-variables.sl
```

The script downloads the release pinned in
[`release.txt`](src/compiler/bootstrap/release.txt), checks its SHA-256 and
source revision, and installs it in `build/installed`. It downloads the build for
LLVM 21; set `SIGIL_RELEASE_LLVM=20` for the one for LLVM 20. To use another
installation, set `SIGIL_TOOLCHAIN` to its absolute directory. To install a
bundle that you built, see the [bootstrap guide](src/compiler/bootstrap/README.md).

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

The compiler is written in Sigil and generates LLVM IR. A small C runtime in
[`src/runtime/`](src/runtime/) is linked into each program.

```text
source.sl -> Lexer -> Parser -> Analyzer -> Code generator -> LLVM IR
                                                                 |
                     executable <- C compiler <- object file <- LLVM
```

| Stage | Folder | Work |
|---|---|---|
| Lexer | `src/compiler/sigil/lexer/` | turns the text into tokens, and indentation into blocks |
| Parser | `src/compiler/sigil/parser/` | builds the syntax tree; the [grammar](src/parser/sigil.ebnf) is normative |
| Analyzer | `src/compiler/sigil/analyzer/` | resolves names and checks types |
| Code generator | `src/compiler/sigil/codegen/` | writes LLVM IR, optimizes it and emits objects |
| Driver | `src/compiler/sigil/driver/` | runs the commands and the linker |

The Python compiler in `src/` is the historical reference and stage zero of the
[bootstrap](src/compiler/bootstrap/README.md).

[`AGENTS.md`](AGENTS.md) has the conventions and test commands for changes to
the compiler.
