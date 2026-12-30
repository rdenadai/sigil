---
sep: 094
status: accepted
proposed: 2026-12-26
approved: 2026-12-26
implemented:
superseded-by:
categories: [toolchain, system]
depends-on: []
related: [038, 072, 078, 084]
---

# External Native Dependencies

> **Status:** accepted. Tracks [#668](https://git.rdenadai.dev/rdenadai/sigil/issues/668).

## Motivation

The compiler builds native programs with external tools and libraries: libuv,
SQLite, zlib and OpenSSL. When one is missing, only OpenSSL ends with a short
message. For the others the compiler prints the whole output of the C
preprocessor. A program with `async fn main` and no `uv.h` gives 41,674 lines,
and the cause is in the last five.

All of them get one way to be found and one message. The numeric work of
[SEP-096](096-fourier-transforms.md), [SEP-097](097-fast-matrix-products.md) and
[SEP-098](098-decompositions.md) is written in Sigil and adds no library.

## Messages

A missing library ends the build with exit status 1 and this text on stderr:

```text
Error: std.data.sqlite needs SQLite 3.37 or later, and the C compiler does not find sqlite3.h
Debian, Ubuntu: sudo apt install libsqlite3-dev
Fedora: sudo dnf install sqlite-devel
macOS: brew install sqlite
Help: docs/lang/std/data/sqlite.md
```

- The first line names the feature of the program that needs the library, the
  library with its oldest version, and what is missing.
- An installed library that is too old has another first line: it says the
  version that was found, and not that the library is missing.
- The commands are suggestions. The compiler never installs or downloads
  anything.
- When the C compiler or the linker fails for another reason, the build prints
  the command and the errors of the tool. It does not claim that an installation
  helps, and it does not print the preprocessed source.

## How a library is found

One internal table has an entry for each library:

| Part | Example |
|---|---|
| features that need it | `std.data.sqlite` |
| name and oldest version | SQLite 3.37 |
| name in `pkg-config`, header, library, one function | `sqlite3`, `sqlite3.h`, `sqlite3`, `sqlite3_open_v2` |
| packages for apt, dnf and Homebrew | `libsqlite3-dev`, `sqlite-devel`, `sqlite` |
| page of the guide | `docs/lang/std/data/sqlite.md` |

The compiler looks in this order:

1. the options of the user, such as `--link-arg` and `--link-search`;
2. `pkg-config`, when it is installed and knows the library;
3. the default paths of the C compiler.

A missing `.pc` file does not prove that a library is missing. `PKG_CONFIG_PATH`,
`CPATH` and `LIBRARY_PATH` already name a library in another folder, so Sigil has
no option or variable of its own for that.

Before it compiles the C runtime, the build checks the header and its version
with one small C file. When the build links, the check links that file too, with
one function of the library: a header alone does not prove that the library is
there. The message then says that the library
is missing, and not the header. It checks only the libraries that the program
uses, so a program without a database never needs SQLite. The check never runs
the file that it makes.

A library that is there but lacks a function that Sigil needs gets a message of its own: it says that the
library was found but cannot be used, and shows the error of the tool.

When several features of a program need the same library, the message names one.

## Decisions

| Question | Decision |
|---|---|
| Order of the search | options of the user, `pkg-config`, default paths; no new option |
| JSON diagnostics | none: the JSON envelope exists only with `--check`, which never compiles C or links |
| Cache of the search | none: it is short, and it runs only for what the program uses. The cache of the runtime objects stays as it is |
| A command that checks the machine (`sigil doctor`) | not now |
| Tools: C compiler, LLVM, solvers | they keep their own messages, which are short already |
| Libraries loaded while the program runs | only `libcrypto`, for [archive passwords](#archive-passwords). It is outside this table and keeps its own error |

## When the program runs

libuv, SQLite, zlib and OpenSSL are linked as shared libraries. A machine that
only runs the program needs the libraries, but not their headers. If one is
missing there, the loader of the system reports it before any code of Sigil runs,
so the program cannot give a better message. The guide says which feature needs
which library.

A static library of Sigil (`--emit=staticlib`) does not contain them either: the
C program that links it adds them.

### Archive passwords

A program with `std.files.archive` does not link OpenSSL, and builds without its
headers. The first password loads the crypto library of the system:
`libcrypto.so.3` or `libcrypto.so.1.1`, and on macOS `libcrypto.3.dylib`, also
from Homebrew. Without it, the call returns an `ArchiveError` whose message says
what to install. TLS and password hashing are different: they link OpenSSL, and
need version 3 with its headers and `pkg-config` to build
([SEP-072](072-tls.md), [SEP-084](084-digests-and-passwords.md)).

## Licenses

Sigil has the MIT license, and external libraries keep their own. The guide names
the license of each library in the same table.

## Tests

- each library without its header, without the library itself, and too old, with
  the exact message;
- a library that only `pkg-config` knows, and one that only the default paths have;
- a library in a folder with a space in its name;
- an unrelated program that builds while the library is missing;
- another failure of the C compiler: short, with the error of the tool.

## Alternatives

- **A public interface where packages register libraries.** A package already
  gives its flags in `sigil.toml` ([SEP-038](038-ffi.md)). Nothing asks for more.
- **An adapter for each provider, with typed results and evidence.** All libraries
  so far are found in the same way, so a table and one function are enough. An
  earlier draft of this SEP has the types.
- **Translate the errors of the linker.** Their text differs between linkers and
  versions. The check before the build finds a missing header or library first.

## See also

- [SEP-059: Numeric Matrices](059-numeric-matrices.md)
- [SEP-089: Linear Algebra](089-linear-algebra.md)
- [SEP index](README.md)

## Revision history

### Update — 2026-12-28

- Linked native dependency discovery to the FFI, TLS, SQLite and security modules.

### Update — 2026-12-30

- Removed FFTW, BLAS and LAPACK as reasons: SEP-096 to SEP-098 are written in Sigil.
- Documented the crypto library that archive passwords load while the program runs, and named the `--link-search` flag.
- A library that is found but lacks a needed function has its own message.
