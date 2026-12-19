---
sep: 039
status: proposed
proposed: 2026-09-22
approved:
implemented:
superseded-by:
---
# Package Manager and Single-File Scripts

> **Status:** proposed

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
json = "0.5.1"
local = { path = "../local" }
```

Like git's `safe.directory`, the walk skips a `sigil.toml` that another user
owns (POSIX) or that cannot be read, and keeps going up. A file planted in a
shared folder such as `/tmp` therefore never becomes the module root, and an
unreadable one never fails every check. A malformed `sigil.toml` that the user
owns is an error. `[package] name` must be an identifier. A project file error
names `sigil.toml` and carries the line and column of the TOML syntax error or
of the offending `[package]` key; it has no error code. Resolved versions and checksums are
stored in a generated `sigil.lock` next to `sigil.toml`.

One `sigil` command holds every tool:

```text
sigil run <file.sl> [args...]     compile and run (implemented)
sigil build <file.sl>             compile to a native executable (implemented)
sigil check <file.sl>             stop after semantic analysis (implemented)
sigil test <file-or-directory>    run tests, SEP-037 (implemented)
sigil fmt [path]                  SEP-035
sigil lint [path]                 SEP-036
sigil new <name>
sigil add <package>
sigil remove <package>
sigil update [package]
sigil tree
```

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

## Semantics

Dependencies use semantic versions. The initial resolver accepts exact versions
and the ranges `^1.2.0`, `~1.2.0`, `>=1.0,<2.0`, and `=1.2.0`. It records the
selected version, source, and checksum in the lock file. A locked build must
not silently change resolved versions. Resolution is staged as path
dependencies first, then registry, git sources, and workspaces.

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
layers. The first implementation should use a local registry fixture or a
configurable registry endpoint rather than assuming a live `sigil.dev` service.

Credentials must never be stored in project manifests or lock files. Registry
authentication belongs in `~/.config/sigil/credentials.toml` or the platform's
equivalent user configuration directory.

## Examples

```text
sigil new demo
sigil add json@0.5.1
sigil run tools/check.sl -- --verbose
```

`sigil run`, `build`, `check`, and `test` exist today; the package commands
are proposed. `sigilc` remains for the editor.

## Edge cases

- A locked dependency whose checksum changes must fail instead of silently
  updating.
- Credentials and local absolute paths must not enter `sigil.lock`.
- A script without a manifest cannot resolve dependencies until its dependency
  source syntax is specified.

## Alternatives considered

- Use an external package manager. Rejected because manifest resolution,
  compiler versioning, and lockfile semantics must be coordinated.
- Make single-file scripts a separate language mode. Rejected; scripts should
  use the same parser and compiler pipeline as project files.

## Open questions

- Exact registry protocol and package archive format.
- Whether lock files use TOML permanently or a compiler-owned format.
- How module roots and package names interact with SEP 013 imports.

## Status

The package manager is proposed. The `sigil` command with `run`, `build`,
`check`, and `test`, `sigil.toml` discovery with `[package] name` and
`version`, and the project module root are implemented; other sections are
ignored for now. Next come path dependencies, lockfile generation, and the
remaining subcommands. Network registry and publishing are separate milestones.

## See also

- [Modules and Imports](013-modules.md)
- [Built-in Formatter](035-formatter.md)
- [Built-in Test Runner](037-test-runner.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
