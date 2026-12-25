# Packages

**Status: implemented.** See [SEP-039](../../proposals/039-package-manager.md).

A package is a folder with a `sigil.toml`. `sigil new hello_app` creates one,
with a `main.sl` to start from. A project lists the packages it uses under
`[dependencies]`:

```toml
[package]
name = "greeter"
version = "0.1.0"

[dependencies]
text = { path = "vendor/text" }
json = { git = "https://example.com/json.git", version = "^1.2" }
csv = "^0.3"
```

The Sigil repository has official packages in its folder `packages`, such as
[`fuzzy`](../packages/fuzzy.md).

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
as `import text.frame`. That also works when you test, lint, or check a module of
the package on its own. A package may import only its own modules, `std`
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
- `{ git = "<url>", folder = "libs/text", version = "^1.2" }`: a package in a
  folder of its repository. See below.
- `"^1.2"` or `{ version = "^1.2", registry = "work" }`: the highest version
  that a registry index lists and the range accepts.

A git URL uses `https`, `ssh`, or `file`, the `user@host:path` form, or an
absolute path. `http://` and `git://` are refused (E0345) because they are not
encrypted, and so is a URL that holds a password or token: git's credential
helpers and ssh keys authenticate instead. Version ranges are
`1.2.0` (exact), `=1.2`, `^1.2.0`, `~1.2.0`, `>=1.0,<2.0`, and `*`.

### A package in a folder

A repository can hold several packages. `folder` says where the `sigil.toml` of
the one you want is, from the top of the repository:

```toml
[dependencies]
text = { git = "https://example.com/all.git", folder = "libs/text", tag = "v1.2.0" }
```

Only the files of that folder are fetched, and only they count for the checksum
in `sigil.lock`. The tags belong to the repository, so its packages share their
versions. The folder must stay inside of the repository: `..`, an absolute path,
and a symbolic link are errors. A link in the package that leads out of the
folder is an error too.

A fetched package cannot have a path dependency. When it needs another package
of its own repository, it names that one with `git` and `folder` too.

## Registries

A registry is a git repository used as an index: one `<name>.toml` file per
package lists its versions, each with the package's git URL, tag, commit, and
checksum. The package itself is fetched from its own repository.

A plain version string such as `csv = "^0.3"` uses your default index, which
you set in `~/.config/sigil/config.toml` (or under `$XDG_CONFIG_HOME`):

```toml
[registry]
index = "https://git.example.com/me/sigil-index.git"
```

Sigil has no built-in index. Without this setting, a plain version is an
error that tells you to set one. A project can name other indexes:

```toml
[registries]
work = "ssh://git@git.example.com/team/sigil-index.git"

[dependencies]
report = { version = "2.0", registry = "work" }
```

Each dependency comes from exactly one index. If `report` is not in `work`,
resolution fails; it never looks in another index, so a public package with
the same name cannot replace a private one. For the same reason, a package
that came from an index takes its own plain versions from that index, not
from your default one. Authentication is git's own
(credential helpers, ssh keys): never put a token in `sigil.toml`.

## Publishing

`sigil publish` adds a version of your package to an index. Commit your work,
tag it with the version from `sigil.toml`, and publish:

```sh
git tag v0.3.0
git push origin v0.3.0
sigil publish --index ../sigil-index   # a clone of the index
git -C ../sigil-index push
```

The project must be the top of its git repository, with no uncommitted
changes, and `HEAD` must carry the tag `v<version>`. Publish checks every
source file of the tagged commit in a temporary copy (`--test` also runs the
tests), refuses path dependencies, computes the checksum of that commit, and
commits the entry into the index clone. It writes nothing into your
repository. It does not push: you push, with your own git credentials.
`--index work` or `--index default` names a registry instead of a folder;
sigil then keeps its own clone and prints where it is. The package URL written
to the index is your `origin` remote, or `--git URL`. A version cannot be
published twice.

A version with a serious mistake can be withdrawn:

```sh
sigil publish --index ../sigil-index --yank 0.3.0
git -C ../sigil-index push
```

New projects, and `sigil update`, then skip it. A project whose `sigil.lock` already
names it still builds, and `sigil fetch` prints a warning. `--unyank 0.3.0` offers it
again.

A program has one version of each package. Two requirements that no single
version satisfies are an error.

## Commands

```sh
sigil add text --path vendor/text
sigil add json --git https://example.com/json.git --version '^1.2'
sigil add text --git https://example.com/all.git --folder libs/text
sigil add csv --version '^0.3'          # from the default index
sigil add report --registry work --version 2.0
sigil remove json
sigil fetch            # fetch what sigil.lock names; lock new dependencies
sigil fetch --locked   # the same, but fail when sigil.lock needs a change
sigil update           # resolve every dependency again
sigil update json      # resolve one dependency again
sigil tree             # print the dependency tree and each package's source or index
```

`sigil build`, `run`, and `test` fetch missing packages and lock new
dependencies before they compile. Only `update` moves a locked version. If a
fetched package does not match its checksum in `sigil.lock`, the command
fails.

Use `sigil fetch --locked` in CI, before the build. It never writes `sigil.lock`, and says
what differs when the file is not up to date:

```text
error[E0343]: sigil.lock does not match the manifest; run `sigil fetch` and commit it:
  'json' is locked as 1.2.0 from git+https://example.com/json.git#4f1c..., but sigil.toml requires ^2.0 from git+https://example.com/json.git
```

`sigil check` and `sigilc --check` never fetch and never write. A dependency
that is not fetched yet is an error that tells you to run `sigil fetch`.

## The lock file

`sigil.lock`, next to `sigil.toml`, records the version, source, and checksum
of every package; for a registry package also the index commit and the
package's repository and commit. Commit it. Fetched git packages live in
`$XDG_CACHE_HOME/sigil` (by default `~/.cache/sigil`), named by checksum.

## Workspaces

A repository with several packages can lock them together. The `sigil.toml` at its
top lists the folder of each one:

```toml
[workspace]
members = ["app", "libs/text"]
```

Each member keeps its own `sigil.toml`, with its name and its dependencies, and
imports still start from its own folder. A member uses another one by its path, as
`text = { path = "../libs/text" }` in `app/sigil.toml`.

There is one `sigil.lock`, next to the `[workspace]` table, and one version of each
package for all members. From any member or from the top, `sigil fetch` and `update`
work on the whole workspace; `sigil test .` at the top runs the tests of all
members. `sigil add` changes the member whose folder you are in. The list has no
patterns: a package that it does not name is a project of its own.

See [`21b-workspace/`](../../examples/02-intermediate/21b-workspace/).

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

[Previous: Testing](09-testing.md) | [Intermediate](README.md) | Next: [Matrices](11-matrices.md)

Designed in: [SEP-039: Package Manager and Single-File Scripts](../../proposals/039-package-manager.md).
