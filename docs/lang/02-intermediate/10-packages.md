# Packages

**Status: partial.** Path and git dependencies, `sigil.lock`, the package
cache, script blocks, and the `sigil fetch`, `add`, `remove`, `update`, and
`tree` commands work. A package registry and publishing are not available yet.
See [SEP-039](../../proposals/039-package-manager.md).

A package is a folder with a `sigil.toml`. A project lists the packages it uses
under `[dependencies]`:

```toml
[package]
name = "greeter"
version = "0.1.0"

[dependencies]
text = { path = "vendor/text" }
json = { git = "https://example.com/json.git", version = "^1.2" }
```

## Importing a package

The first part of an import names a dependency. The rest is a module path
inside the package folder, so `import text.banner` loads
`vendor/text/banner.sl`:

```sigil
import text.banner

fn main() -> None:
    print(text.banner.banner('sigil'))
```

Inside a package, a module imports its siblings through the package name, such
as `import text.frame`. A package may import only its own modules, `std`
modules, and the packages it declares. A program may import only the packages
it declares itself, not the dependencies of its dependencies; a local module
with the name of such a package is still found.

The dependency key must be an identifier and must match the package's
`[package] name`. A local module or folder with the name of a dependency is an
error. `import text` alone is an error: import a module of the package.

## Sources

- `{ path = "../lib" }`: a folder, relative to the manifest that names it. A
  path through a symlink prints a warning, and the lock file records the
  real folder.
- `{ git = "<url>", version = "^1.2" }`: the highest `vX.Y.Z` tag of the
  repository that the range accepts. Without `version`, `tag`, or `rev`,
  any version tag matches.
- `{ git = "<url>", tag = "v1.2.0" }` or `{ git = "<url>", rev = "<commit>" }`:
  one tag or one revision.

A git URL uses `https`, `ssh`, or `file`, the `user@host:path` form, or an
absolute path. `http://` and `git://` are refused (E0345) because they are not
encrypted, and so is a URL that holds a password or token: git's credential
helpers and ssh keys authenticate instead. Version ranges are
`1.2.0` (exact), `=1.2`, `^1.2.0`, `~1.2.0`, `>=1.0,<2.0`, and `*`. A plain
version string such as `json = "0.5.1"` names a registry package, which is
not supported yet.

A program has one version of each package. Two requirements that no single
version satisfies are an error.

## Commands

```sh
sigil add text --path vendor/text
sigil add json --git https://example.com/json.git --version '^1.2'
sigil remove json
sigil fetch            # fetch what sigil.lock names; lock new dependencies
sigil update           # resolve every dependency again
sigil update json      # resolve one dependency again
sigil tree             # print the dependency tree
```

`sigil build`, `run`, and `test` fetch missing packages and lock new
dependencies before they compile. Only `update` moves a locked version. If a
fetched package does not match its checksum in `sigil.lock`, the command
fails.

`sigil check` and `sigilc --check` never fetch and never write. A dependency
that is not fetched yet is an error that tells you to run `sigil fetch`.

## The lock file

`sigil.lock`, next to `sigil.toml`, records the version, source, and checksum
of every package. Commit it. Fetched git packages live in
`$XDG_CACHE_HOME/sigil` (by default `~/.cache/sigil`), named by checksum.

## Scripts

A single file can declare dependencies in a block of comment lines at its top:

```sigil
#!/usr/bin/env sigil
# /// sigil
# [dependencies]
# text = { path = "vendor/text" }
# ///
import text.banner

fn main() -> None:
    print(text.banner.banner('script'))
```

Paths start at the script's folder, and the lock file is `<script>.lock`, such
as `tool.sl.lock`. A file inside a project declares its dependencies in
`sigil.toml` instead.

See the runnable project in
[`21-packages/`](../../examples/02-intermediate/21-packages/).

[Previous: Testing](09-testing.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)
