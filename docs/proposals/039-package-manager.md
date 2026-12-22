---
sep: 039
status: partial
proposed: 2026-09-22
approved: 2026-12-18
implemented:
superseded-by:
---
# Package Manager and Single-File Scripts

> **Status:** partial

## Motivation

Projects need reproducible dependency resolution, while small scripts should
run without boilerplate project setup. A package manifest and a single-file run
mode can share dependency fetching and caching without changing Sigil source
syntax.

## Syntax

Project metadata lives in one `sigil.toml`, found by walking up from the
target path. Its sections are `[package]`, `[dependencies]`, and `[lint]`
(SEP-036); there is no `[fmt]` section.

```toml
[package]
name = "example"
version = "0.1.0"

[dependencies]
local = { path = "../local" }
json = { git = "https://example.com/json.git", version = "^0.5" }
pinned = { git = "https://example.com/pinned.git", tag = "v2.0.0" }
exact = { git = "git@example.com:exact.git", rev = "4f2a9c1" }
later = "0.5.1"                  # registry version: a later milestone
```

Like git's `safe.directory`, the walk skips a `sigil.toml` that another user
owns (POSIX) or that cannot be read, and keeps going up. A file planted in a
shared folder such as `/tmp` therefore never becomes the module root, and an
unreadable one never fails every check. A malformed `sigil.toml` that the user
owns is an error. `[package] name` must be an identifier. A project file error
names `sigil.toml` and carries the line and column of the TOML syntax error or
of the offending `[package]` key; it has no error code. There is no `edition`
field. Resolved versions and checksums are stored in a generated `sigil.lock`
next to `sigil.toml`.

A dependency key is an identifier other than `std`, and it must equal the
`[package] name` of the package it names. A dependency is a table with exactly
one of `path` and `git`. A git dependency takes at most one of `tag`, `rev`,
and `version`; without one, any `vX.Y.Z` tag matches. Unknown keys are errors
(E0343, at the line of the key).

One `sigil` command holds every tool:

```text
sigil run <file.sl> [args...]     compile and run (implemented)
sigil build <file.sl>             compile to a native executable (implemented)
sigil check <file.sl>             stop after semantic analysis (implemented)
sigil test <file-or-directory>    run tests, SEP-037 (implemented)
sigil fmt [path]                  SEP-035 (implemented)
sigil lint [path]                 SEP-036
sigil new <name>
sigil add <name> (--path DIR | --git URL [--tag T | --rev R | --version RANGE])
sigil remove <name>
sigil fetch [project-or-script]
sigil update [package...] [--target project-or-script]
sigil tree [project-or-script]
```

`fetch` fetches what `sigil.lock` names and resolves dependencies that are not
locked yet. `update` resolves again, ignoring the locked versions of the named
packages, or of every package. `add` and `remove` edit the `[dependencies]`
line of `sigil.toml` in place and keep the rest of the file; `add` restores the
manifest when the new dependency cannot be resolved. `add --path` takes a path
from the working folder and writes it relative to the project.

`sigil <file.sl>` is short for `sigil run <file.sl>`. `sigilc <file.sl>
[--run|--check|--test|...]` keeps its flags: it is the VS Code extension
contract. Both commands are installed through `[project.scripts]` in
`pyproject.toml`. An unknown subcommand is an error. A first argument that is
an existing file and not a subcommand name also runs as `sigil run`, so a
shebang script needs no `.sl` extension; a file named like a subcommand
(`run`, `test`) must be written as `./run`. `sigil` refuses to build such a
script into its own folder, where the executable would replace the source.
`sigilc` still requires the `.sl` extension.

Scripts may use a shebang and receive arguments after `--`:

```sigil
#!/usr/bin/env sigil
print('hello')
```

A script outside a project declares dependencies in a block at its top, in the
style of Python's PEP 723. The block may follow a shebang, blank lines, and
comments. Every line between `# /// sigil` and `# ///` starts with `#`, and the
text after `# ` is TOML with a `[dependencies]` table:

```sigil
#!/usr/bin/env sigil
# /// sigil
# [dependencies]
# text = { path = "vendor/text" }
# ///
import text.banner
```

Paths start at the script's folder, and its lock file is `<script>.lock`, such
as `tool.sl.lock`. A block without its closing line is an error, and so are a
second block and a block in a file that belongs to a project. A TOML error in
the block is reported at its line in the script.

## Semantics

Dependencies use semantic versions. The resolver accepts exact versions
(`1.2.0`) and the ranges `^1.2.0`, `~1.2.0`, `>=1.0,<2.0`, `=1.2.0`, and `*`;
a range may omit trailing parts (`^1.2`). As in cargo, a partial version
stands for every version it names: `>1.2` means `>=1.3.0` and `<=1.2` means
`<1.3.0`. A git version range matches the
repository's `vX.Y.Z` tags, and the highest match wins. Pre-release tags never
match. It records the selected version, source, and checksum in the lock file.
A locked build must not silently change resolved versions. Resolution is
staged as path and git dependencies first, then a registry and workspaces.

In project mode the module root is the directory holding `sigil.toml`: local
imports of every file in the project, test files included, resolve from it,
and an entry file declares its path from it, like an imported module.
Text diagnostics, assertion locations and `sigil test` name every project file
by its path from the working directory, or by its absolute path outside it. The
`--check --format=json` envelope keeps the names that SEP-034 defines, whatever
the working directory.
Without `sigil.toml`, imports resolve from the folder of the compiled file.
Folder commands (`test`, `fmt`, `lint`) share one discovery rule: every `*.sl`
file, skipping hidden folders and symlinks.

`sigil run file.sl` compiles one file without requiring a manifest, supports a
shebang, and preserves the normal compiler diagnostic format. Compiler options
go before the file; every argument after the file goes to the program, and a
single `--` right after the file is dropped. Unlike `sigilc --run`, it does not
stop the program after 10 seconds. Caching artifacts by source hash, compiler
version, and dependency hash is still to come.

Registry access, publishing, workspaces, and remote `sigil exec` are later
layers. The registry will be a static-file index, tested with a local fixture;
no live service is assumed.

Credentials must never be stored in project manifests or lock files. Registry
authentication belongs in `~/.config/sigil/credentials.toml` or the platform's
equivalent user configuration directory.

### Import mapping

The first part of an import path is a dependency key. That package's folder
becomes an extra source root, like `std`: `import json.parse` loads
`parse.sl` in the `json` package, and that module is named `json.parse`. A
`module` declaration in it, when present, must say `json.parse`. `import json`
alone is an error, as `import std` is.

- The program may import its own local modules, `std.*`, and the packages it
  declares. Only declared packages are package roots for the program: a local
  module named like a dependency of a dependency is still found. Importing a
  package it does not declare, when no local module has its name, is E0341.
- A package's modules may import only `<own name>.*`, `std.*`, and the
  packages that package declares; anything else is E0341.
- A local module or folder with the name of a dependency (`json.sl` or `json/`
  under the module root) is E0339, unless that folder is the path dependency
  itself. The analyzer finds modules by name, so one module name that would
  hold both a local module and a package module is E0339 too.
- A declared package that is not available is E0342 when a module imports it:
  a git package that is not fetched, or a registry package. The message says
  to run `sigil fetch`.
- Invalid dependency declarations, lock files, and script blocks are E0343.

### Resolution

One version of each package per program. Resolution walks dependencies breadth
first. Path dependencies resolve relative to the manifest that declares them; a
git package cannot declare path dependencies, nor git dependencies with a
`file:` URL or an absolute path. A second requirement for a
package must accept the package already chosen: the same folder for a path,
the same URL and `tag` or `rev` for a pinned git source, a version in its range
for a git range. When two git ranges disagree, the resolver retries with the
highest tag that every range accepts. When none exists, or the sources differ,
the program has a version conflict, E0340, reported at the requirement that
fails.

Online resolution (`fetch`, `add`, `remove`, `update`, and `build`, `run`, and
`test` before they compile) keeps every locked git package whose entry still
matches its requirement, and fetches only what the cache lacks. Offline
resolution (`check` and the compile step itself, including `sigilc`) reads the
manifests, the lock file, and the cache, and never writes.

### Lock file

`sigil.lock` is TOML written by a small compiler-owned emitter and read with
`tomllib`. Packages are sorted by name and keys come in a fixed order, so equal
resolutions give equal bytes; the file is replaced atomically and only when it
changes. A project with no dependencies and no lock file gets none.

```toml
# Generated by sigil. Do not edit by hand.
version = 1

[[package]]
name = "json"
version = "0.5.3"
source = "git+https://example.com/json.git#4f2a9c1..."
checksum = "sha256:..."

[[package]]
name = "local"
version = "0.1.0"
source = "path+../local"
```

`source` is `path+<path relative to the project>` or `git+<url>#<commit>`;
a pinned git dependency adds its reference before the commit:
`git+<url>?tag=v2.0.0#<commit>` or `git+<url>?rev=4f2a9c1#<commit>`. `checksum`
is the SHA-256 of the package's file tree: each file's relative POSIX path and
content digest (a symlink's target), in path order, without `.git`. Path
dependencies have no checksum. A lock entry must have a full commit and a
`sha256:` checksum of 64 hex digits, so no lock entry can name a path outside
the cache.

### Cache and git

Fetched packages live in `$XDG_CACHE_HOME/sigil`, or `~/.cache/sigil` when the
variable is unset: `git/<hash of the URL>` holds a bare mirror of each
repository, and `src/<checksum>` the files of one commit, written into `tmp/`
and renamed into place. The files are the bytes the commit stores, read with
`git ls-tree` and `git cat-file`: no `.gitattributes` conversion, `export-subst`,
or filter runs, so the checksum does not depend on the machine or on later
tags. A path with `.`, `..`, or `.git` parts, a path under a symlink, and a
symlink that leaves the package are refused. A fetched tree whose checksum
differs from the lock fails the command.

The system `git` runs with a list of arguments, never through a shell, with
`--` or `--end-of-options` before every URL and revision, with
`GIT_TERMINAL_PROMPT=0`, with ssh in batch mode unless the user sets
`GIT_SSH_COMMAND` or `GIT_SSH`, and with the `ext` and `fd` transports turned off. A
git URL may use `https`, `ssh`, or `file`, the `user@host:path` form, or an
absolute path. `http://` and `git://` are refused with E0345: they are neither
encrypted nor authenticated, so anyone on the network path could replace the
code. A URL that holds credentials (`user:password@`, or any user name in an
`https` URL, which is how tokens are passed) is E0345 too: git's credential
helpers and ssh keys authenticate instead, so no secret reaches `sigil.toml` or
`sigil.lock`. A URL may not start with `-` or contain `::` or spaces. A `tag`
or `rev` may not start with `-`. A path dependency
reached through a symlink prints a warning, and the lock file records its real
folder.

## Examples

```text
sigil add text --path vendor/text
sigil add json --git https://example.com/json.git --version '^0.5'
sigil tree
sigil run tools/check.sl -- --verbose
```

[`docs/examples/02-intermediate/21-packages/`](../examples/02-intermediate/21-packages/)
is a runnable project with a path dependency. `sigil new` and the registry
form `sigil add json@0.5.1` are proposed. `sigilc` remains for the editor.

## Edge cases

- A locked dependency whose checksum changes must fail instead of silently
  updating.
- Credentials and local absolute paths must not enter `sigil.lock`. Paths are
  written relative to the project. A git URL is written as `sigil.toml` gives
  it, so a local repository named by absolute path or `file://` URL appears
  as written; relative git paths are rejected.
- A dependency that no module imports does not fail `check`, even when it is
  not available.
- A program that imports a package and a local module of the same name would
  be ambiguous, so the local name is an error.

## Alternatives considered

- Use an external package manager. Rejected because manifest resolution,
  compiler versioning, and lockfile semantics must be coordinated.
- Make single-file scripts a separate language mode. Rejected; scripts should
  use the same parser and compiler pipeline as project files.

## Open questions

- Exact registry protocol and package archive format. The approved direction:
  a static-file index, reproducible `.tar.gz` archives (sorted, mtime 0,
  extracted with the `data` filter) and a SHA-256 checksum.
- Resolved: lock files are TOML written by a compiler-owned emitter.
- Resolved: the first part of an import names a package (see Import mapping).

## Status

Partial. Implemented:

- The `sigil` command with `run`, `build`, `check`, and `test`; `sigil.toml`
  discovery and the project module root.
- `[dependencies]` with path and git sources, version ranges against `vX.Y.Z`
  tags, `tag`, and `rev`; the import mapping and its E0339-E0343 diagnostics.
- `sigil.lock`, the content-addressed cache, and offline `--check`.
- `sigil fetch`, `add`, `remove`, `update`, and `tree`; `build`, `run`, and
  `test` fetch before they compile.
- Script dependency blocks.

Not implemented yet:

- `sigil new` and `lint` (SEP-036).
- A registry, its archive format, publishing, and workspaces.
- An entry file without `main` that runs its top-level statements; today it
  passes `--check` and fails at link time.
- Program arguments through `std.env.args()`.
- Caching build artifacts by source hash, compiler version, and dependency
  hash.
- Verifying a cached tree when it is used. The checksum is checked when a
  package is fetched; a tree already in the cache is trusted.

## See also

- [Modules and Imports](013-modules.md)
- [Built-in Formatter](035-formatter.md)
- [Built-in Test Runner](037-test-runner.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
