# Getting Started

This page takes you from nothing to a small project with a test. It assumes
that you know Python. The compiler runs on Linux x86-64.

## Install

You need:

- **glibc 2.38 or later**, as in Ubuntu 24.04;
- **Git** and **curl**, to get the compiler;
- the **[LLVM](https://releases.llvm.org/) 21** shared library, **libuv 1** and **OpenSSL 3**, which the compiler
  loads;
- **a C compiler** (`cc`) and **binutils**, to link programs;
- **z3**, only for [`--verify`](04-expert/17-static-verification.md) and strict code.

Programs that use some features need more:

- the **libuv** headers and `pkg-config`, only for programs with `async` code;
- **zlib**, only for programs with [`std.files.gzip`](std/files/gzip.md) or [`std.files.archive`](std/files/archive.md).
  Archives with a password also need **OpenSSL 1.1 or later**, which most systems have.
- **SQLite** 3.37 or later, and libuv, only for programs with [`std.data.sqlite`](std/data/sqlite.md).
- **OpenSSL 3** and `pkg-config`, only for programs with [TLS](std/network/net.md#tls) or [passwords](std/files/digest.md#passwords).

Ubuntu 24.04 has no LLVM 21 of its own. Add the repository of
[LLVM packages for Debian and Ubuntu](https://apt.llvm.org/):

```sh
sudo apt install ca-certificates curl gpg
sudo curl -fsSL https://apt.llvm.org/llvm-snapshot.gpg.key -o /usr/share/keyrings/apt.llvm.org.asc
gpg --show-keys --with-fingerprint /usr/share/keyrings/apt.llvm.org.asc
```

Continue only if the fingerprint is `6084 F3CF 814B 57C1 CF12  EFD5 15CF 4D18 AF4F 7421`.

```sh
echo 'deb [signed-by=/usr/share/keyrings/apt.llvm.org.asc] https://apt.llvm.org/noble/ llvm-toolchain-noble-21 main' \
    | sudo tee /etc/apt/sources.list.d/llvm.list
sudo apt update
sudo apt install git build-essential libllvm21 libuv1-dev libsqlite3-dev libssl-dev pkg-config zlib1g-dev
```

On another system, check the version of its `llvm` package first.

Then get the compiler, and put its `sigil` command on your `PATH`:

```sh
git clone https://git.rdenadai.dev/rdenadai/sigil.git
bash sigil/src/compiler/bootstrap/fetch-release.sh
export PATH="$PWD/sigil/bin:$PATH"
sigil --version
```

The script downloads the release pinned in
[`release.txt`](../../src/compiler/bootstrap/release.txt), checks its SHA-256 and source revision, and installs it in
`sigil/build/installed`.

## Your first program

Save this as `hello.sl`:

```sigil
fn main() -> None:
    let name = 'Ana'
    print(`Hello, {name}!`)
```

```console
$ sigil run hello.sl
Hello, Ana!
```

`main` is where a program starts. `let` declares a variable, and a string in
backticks is what Python calls an f-string.

`sigil run` compiles the file to a native program in `build/` and starts it. To
get only the program, use `sigil build hello.sl` and run `./build/hello`.

## Let the compiler find mistakes

Types are checked before anything runs. `sigil check` does only that, so it is
fast and writes no files. With `{nome}` instead of `{name}`:

```console
$ sigil check hello.sl
error[E0361]: Undefined variable 'nome'
  --> hello.sl:3:20
   |
 3 |     print(`Hello, {nome}!`)
   |                    ^^^^
```

[Reading Compiler Errors](tools/errors.md) explains the parts of this message.

## Start a project

A project is a folder with a `sigil.toml`. `sigil new` creates one:

```console
$ sigil new greeter
Created package 'greeter' in greeter
$ cd greeter
```

It holds `sigil.toml`, a `main.sl`, and a `.gitignore` for `build/`. Add a module
next to them, `greeting.sl`:

```sigil
export fn greet(name: string) -> string:
    if name.trim().len() == 0:
        return 'Hello!'
    return `Hello, {name.trim()}!`

test 'greet names the person':
    assert greet(' Ana ') == 'Hello, Ana!'

test 'greet accepts an empty name':
    assert greet('') == 'Hello!'
```

Other modules see only what a module marks with `export`. Now use it in
`main.sl`:

```sigil
import std.system.env as env
from greeting import greet

fn main() -> None:
    for name in env.args():
        print(greet(name))
```

What follows the file name goes to the program:

```console
$ sigil run main.sl Ana Bia
Hello, Ana!
Hello, Bia!
```

## Run the tests

`test` blocks live next to the code they check. `sigil test .` runs all the
tests of the folder:

```console
$ sigil test .
running 2 tests from greeting.sl
test greet names the person ... ok
test greet accepts an empty name ... ok

2 passed, 0 failed
```

Before you commit, `sigil fmt` formats the files and `sigil lint` looks for
unused names and code that never runs.

## If you come from Python

| Python | Sigil | Read more |
|---|---|---|
| `x = 1`, then `x = 2` | `let x = 1`, then `x := 2` | [Bindings](01-basics/02-bindings.md) |
| `f'{name}'`, `'a' + 'b'` | `` `{name}` ``; `+` does not join strings | [Strings](01-basics/04-strings.md) |
| `while x > 0:`, `elif` | `loop x > 0:`, `else if` | [Control flow](01-basics/06-control-flow.md) |
| `for name, age in ages.items():` | `for name, age in ages:` | [Control flow](01-basics/06-control-flow.md) |
| `if items:` | `if len(items) > 0:`; a condition is a `bool` | [Control flow](01-basics/06-control-flow.md) |
| `a if test else b` | `test ? a : b` | [Operators](01-basics/05-operators.md) |
| `lambda x: x + 1` | `lambda x => x + 1` | [Functions](01-basics/07-functions.md) |
| `items[0]`, `ages['Ana']` | `items.get(0)`, `ages.get('Ana', 0)` | [Collections](02-intermediate/01-collections.md) |
| `[f(x) for x in items]` | `items \|> transform(f) \|> to_list()` | [Lazy pipelines](04-expert/07-iterators.md) |
| `Optional[int]` | `Option[int32]` | [Optional values](01-basics/03-values.md#optional-values) |
| `@dataclass(frozen=True)` | `record` | [Records](03-advanced/01-records.md) |
| `raise`, `try`/`except` | return a `Result`, `try` | [Result](03-advanced/03-result.md) |

## Next

- Learn the language in order, from [Basics](01-basics/README.md).
- Build something larger: the [temperature monitor](temperature-monitor.md).
- Look something up: the [language guide](README.md) lists every page.
