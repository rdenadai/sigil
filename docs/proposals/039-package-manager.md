---
sep: 039
status: implemented
proposed: 2026-09-22
approved: 2026-12-18
implemented: 2026-12-23
superseded-by:
categories: [toolchain]
depends-on: [013]
related: [035, 036, 037]
---
# Package Manager and Single-File Scripts

> **Status:** implemented

**Guide:** [Packages](../lang/02-intermediate/10-packages.md), [`sigil` commands](../lang/tools/README.md). **Example:** [`main.sl`](../examples/02-intermediate/21-packages/main.sl).

## Motivation

Projects need reproducible dependency resolution, while small scripts should
run without boilerplate project setup. A package manifest and a single-file run
mode can share dependency fetching and caching without changing Sigil source
syntax.

## Syntax

Project metadata lives in one `sigil.toml`, found by walking up from the
target path. Its sections are `[package]`, `[dependencies]`, `[registries]`,
`[workspace]`, `[lint]` (SEP-036), and `[verify]` (SEP-055); there is no `[fmt]` section.

```toml
[package]
name = "example"
version = "0.1.0"

[dependencies]
local = { path = "../local" }
json = { git = "https://example.com/json.git", version = "^0.5" }
pinned = { git = "https://example.com/pinned.git", tag = "v2.0.0" }
exact = { git = "git@example.com:exact.git", rev = "4f2a9c1" }
marks = { git = "https://example.com/all.git", folder = "libs/marks", version = "^1.0" }
text = "^1.2"                     # a version from the default registry index
corp = { version = "2.0", registry = "work" }

[registries]
work = "ssh://git@git.example.com/team/sigil-index.git"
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
`[package] name` of the package it names. A dependency is a version string
(a registry version from the default index), or a table with one of `path`,
`git`, and `version`. A git dependency takes at most one of `tag`, `rev`, and
`version`; without one, any `vX.Y.Z` tag matches. `folder` names the folder of the
package when it is not at the top of the repository: a plain relative path, so
an absolute path and one with `..` are errors (E0343). A registry table holds
`version` and, optionally, `registry`, the name of an index declared in
`[registries]`. Unknown keys and undeclared registry names are errors (E0343,
at the line of the key).

One `sigil` command holds every tool:

```text
sigil run <file.sl> [args...]     compile and run (implemented)
sigil build <file.sl>             compile to a native executable (implemented)
sigil check <file.sl>             stop after semantic analysis (implemented)
sigil test <file-or-directory>    run tests, SEP-037 (implemented); --sanitize=address checks C memory
sigil fmt [path]                  SEP-035 (implemented)
sigil lint [path]                 SEP-036 (implemented)
sigil new <folder>
sigil add <name> [--path DIR | --git URL [--folder DIR] [--tag T | --rev R] | --registry NAME] [--version RANGE]
sigil publish [project] [--index PATH-OR-NAME] [--git URL] [--test]
sigil publish [project] [--index PATH-OR-NAME] --yank VERSION | --unyank VERSION
sigil remove <name>
sigil fetch [project-or-script] [--locked]
sigil update [package...] [--target project-or-script]
sigil tree [project-or-script]
```

`fetch` fetches what `sigil.lock` names and resolves dependencies that are not
locked yet. `fetch --locked` is for CI: it never writes the lock file and fetches
nothing that the lock does not name. A missing lock file, or one that a plain
`fetch` would change, is E0343, with a line for each package that differs. A tag
that moved is not a difference: the lock names the commit.

`add` without `--path` or `--git` adds a registry dependency, `*`
when no `--version` is given. `new` creates a folder with a `sigil.toml`
(`[package] name` is the folder name, which must be an identifier, and
`version = "0.1.0"`), a `main.sl` that prints a greeting, and a `.gitignore`
for `build/`; it refuses a folder that exists. `update` resolves again, ignoring the locked versions of the named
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

Scripts may leave out `main` ([SEP-007](007-functions.md)), use a shebang, and receive arguments after `--`:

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
repository's `vX.Y.Z` tags, a registry range the versions of the index file,
and the highest match wins. Pre-release tags never
match. It records the selected version, source, and checksum in the lock file.
A locked build must not silently change resolved versions.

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
stop the program after 10 seconds.

Remote `sigil exec` is a later layer, with a proposal of its own.

Credentials are never stored in `sigil.toml`, `sigil.lock`, or index files.
Every fetch, of a package or of an index, goes through the system `git`, so
git's credential helpers and ssh keys authenticate; sigil has no credential
file of its own.

### Build cache

`build`, `run`, and `test` keep the object file of each program in
`.sigil-cache` in the build folder, and a build whose inputs did not change
skips analysis, code generation, `opt`, and `llc`. The key of an entry is a
SHA-256 of everything that decides the object file:

- each module of the program, in initialization order: its name, the file name
  that diagnostics and assertions print, and the hash of the bytes that were
  parsed; this covers the modules of packages and of `std`;
- the state (path, size, inode, and times) of every source file of the compiler
  and of llvmlite, and of its LLVM library, with the Python version and the
  machine;
- the state of `llc` (and `opt` with `--optimize`), of the LLVM libraries beside
  it and in the folders of `LD_LIBRARY_PATH`, of the libraries that `LD_PRELOAD`
  names, and of the dynamic linker's cache, with the two variables;
- the options that change the code: `--optimize`, a test build, and a `main` in
  a C object.

Sources are always read and parsed, since an added file or an edited manifest
can change what an import means; errors are never cached. The link always runs
too: its result depends on C libraries, linker scripts, and variables that no
key covers. It takes about 0.1 seconds.

The objects of the C runtime are the same for every program, so they are kept for
the user, in `$XDG_CACHE_HOME/sigil/runtime` (by default `~/.cache/sigil/runtime`).
The key of an object is a hash of the C compiler (its path, file state, version, and
search paths), the flags, and the preprocessed source. A build that finds every object
takes no lock. Another one compiles what is missing under a lock, and an object appears
only when it is complete. An object whose size is not the one that the compiler gave it
is compiled again. When a link fails, the message names the folder, because deleting it
also replaces an object with other damage. What no build used for 30 days is dropped.

The linker reads these objects, so another user must not be able to place one. The
folder and its missing parents are created for the owner only. The folder is used only
when it belongs to the user and no other user can write to it or to a folder on the way
to it, also through links (a folder with the sticky bit, such as `/tmp`, is accepted). On
Linux, a folder that its group can write to and that has a POSIX access control list is
refused. Not checked are the access control lists of other systems and of network file
systems, and whether the private group of the user is also the main group of another user.
When the folder is not safe, or an object cannot be compiled there (such as on a full
disk), the build folder of the program keeps the objects, in `.sigil-runtime`. `--check`
does not use the cache.

Every build writes its files in a private folder inside the build folder, saves
the entry from there, and then moves the files to their public names. The
compiler never reads the public files back, so builds that run at the same time
cannot mix, even when two programs of one name share a build folder; the public
files then hold what the last one wrote. `--run` and `test` start the program
from the private folder. An entry is one file with its own checksum, replaced
atomically, and a damaged one is built again. A build folder keeps at most
64 MiB, dropping the entries used least recently, and an object larger than
that is not kept; deleting the build
folder clears it. Builds with `--verbose` or another `--emit` than `exe` do not
use the cache, and nothing is saved when a file of the compiler changed since
it started. A wrapper script named `llc` is identified by its own file, not by
the tool it calls.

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
- A module of a package can be compiled on its own, by `check`, `test`, `lint`,
  or `run`: the package's own name then resolves in its folder, and the
  `module` declaration may say `json.parse` for `parse.sl`. A local folder or
  file with that name comes first. A dependency, direct or not, with the name of
  the program's package is a version conflict (E0340), unless it is that same
  folder.
- A package's modules may import only `<own name>.*`, `std.*`, and the
  packages that package declares; anything else is E0341.
- A local module or folder with the name of a dependency (`json.sl` or `json/`
  under the module root) is E0339, unless that folder is the path dependency
  itself. The analyzer finds modules by name, so one module name that would
  hold both a local module and a package module is E0339 too.
- A declared package that is not available is E0342 when a module imports it:
  a git or registry package that is not fetched (the message says to run
  `sigil fetch`), or a registry version with no index configured.
- Invalid dependency declarations, lock files, and script blocks are E0343.

### Resolution

One version of each package per program. Resolution walks dependencies breadth
first. Path dependencies resolve relative to the manifest that declares them; a
git package cannot declare path dependencies, nor git dependencies with a
`file:` URL or an absolute path. A second requirement for a
package must accept the package already chosen: the same folder for a path,
the same URL, `folder`, and `tag` or `rev` for a pinned git source, the same URL
and `folder` and a version in its range for a git range. The tags belong to the repository, so
the version of a package in a folder is the version of the tag. When two git ranges disagree, the resolver retries with the
highest tag that every range accepts. When none exists, or the sources differ,
the program has a version conflict, E0340, reported at the requirement that
fails.

Online resolution (`fetch`, `add`, `remove`, `update`, and `build`, `run`, and
`test` before they compile) keeps every locked git package whose entry still
matches its requirement, and fetches only what the cache lacks. Offline
resolution (`check` and the compile step itself, including `sigilc`) reads the
manifests, the lock file, and the cache, and never writes.

### Workspaces

A workspace is several packages in one repository with one lock file. The
`sigil.toml` of its root lists them:

```toml
[workspace]
members = ["app", "libs/text"]
```

- A member is a plain relative path of a folder with its own `[package]`.
  Patterns, control characters, `..`, absolute paths, symlinks, repeated folders or package names,
  and a member that is itself a workspace are errors (E0343). `members` is the
  only key.
- A member stays a project: its folder is the module root of its files, and its
  own `[dependencies]`, `[registries]`, `[lint]`, and `[verify]` apply, never the root's. A
  member uses another member with an ordinary path dependency.
- `sigil.lock` is in the root folder, and its paths start there. Resolution
  takes the dependencies of the root and of every member together, so a
  workspace has one version of each package; members that need different ones
  are a version conflict (E0340). A lock file in a member's folder is not used,
  and online resolution warns about it.
- The nearest `[workspace]` above a project decides. A project that it does not
  list is not a member and keeps its own lock file. Other manifests above a
  project are not read further, so a mistake in them is not reported.
- The root may have a `[package]` too, and is then the first member. Without
  one it cannot have `[dependencies]`, be published, or be a dependency.
- `fetch`, `update`, and the fetch before `build`, `run`, and `test` work on the
  whole workspace from any folder in it. `tree` prints the package of its target,
  or every member at the root. `add` and `remove` edit the manifest of the
  member that holds the working folder.
- `sigil publish` needs a package at the top of its git repository, because an
  index entry names a repository and not a folder in it. A member in a
  subfolder cannot be published; other projects can use it as a git dependency
  with `folder`.

### Registry

A registry is a git repository used as an index; there is no server and no
archive format. The index holds one file per package, `<name>.toml`, at its
root, written by the same kind of compiler-owned emitter as the lock file:

```toml
# Generated by sigil publish. Do not edit by hand.
name = "json"

[[version]]
version = "1.2.0"
git = "https://git.example.com/me/json.git"
tag = "v1.2.0"
commit = "4f2a9c1..."
checksum = "sha256v2:..."
```

Each version names the package's git repository, the tag it was published
from, the full commit, and the checksum of the commit's file tree (the same
checksum as a git dependency). The package is fetched from its repository like
a git package; the index only says which commit, and with which files.

- `json = "1.2"` resolves through the default index, the `index` key under
  `[registry]` in the user configuration, `$XDG_CONFIG_HOME/sigil/config.toml`
  or `~/.config/sigil/config.toml`. The compiler holds no built-in URL: with no
  configured index a registry version is an error that says how to set one.
- `[registries] name = "<git URL>"` declares other indexes, and
  `{ version = "2.0", registry = "name" }` selects one. A registry name is
  resolved in the manifest that uses it.
- A package fetched from an index resolves its own bare versions through that
  same index, never the default index of the user who builds. A private
  package therefore never pulls a public package that shares a name.
- One index per dependency. A name missing from its index is an error, never a
  lookup in another index, so a public package cannot take the place of a
  private one (dependency confusion).
- Online resolution reads the index file at the current commit of the index's
  default branch (`HEAD`). Index entries must be well formed, their git URLs
  pass the same rules as git dependencies, and an index that is not local may
  not name a local repository; a bad entry fails the whole file.
- A fetched tree whose checksum differs from the index entry fails the command.
- A version is immutable: `sigil publish` refuses a version already listed.
- A version can be yanked: its entry gets `yanked = true`, and nothing else
  changes. A new resolution skips it, also for an exact requirement, and when
  only yanked versions match, the error (E0340) names them. A lock file that
  names it keeps working, since its commit and checksum stay in the index.
  `sigil fetch`, and any command that has to fetch the package, reads the
  current index and warns; without the network, or when everything is cached,
  `build`, `run`, and `check` say nothing. `sigil update` moves to another
  version.
- `sigil tree` names the index of each registry package, as
  `json 1.2.0 (index <url>)`.

`sigil publish` adds the current version of a project to an index without any
web API. The project folder must be the top of a git repository with a clean
working tree whose `HEAD` carries the tag `v<version>`; `[package] version` is
required, and path dependencies and local git dependencies are refused. It
computes the checksum of the tagged commit and checks every source file of a
temporary copy of that commit's files (`--test` also runs `sigil test`), so
what is validated is exactly what consumers fetch and nothing, not even a
`sigil.lock`, is written into the repository. It then confirms the working
tree is still clean, writes the entry into a local clone of the index,
commits it there, and prints the `git push` to run. `--index` takes the
path of a clone, or a registry name (`default` for the default index), which
publish clones into the cache folder `index/` (or fast-forwards) first. The
package's git URL is its `origin` remote unless `--git URL` names another; it
follows the git URL rules and may not be local, for any index, since other
machines cannot fetch it.

`sigil publish --yank VERSION` marks a listed version as yanked in the same way:
it commits to the clone and prints the push to run. It needs only the project's
name and index, not a clean or tagged repository. `--unyank VERSION` takes the
mark away. A version that is not listed, or already has the wanted state, is an
error. The key is written only when it is `true`, so index files without yanked
versions keep their bytes; a compiler older than this key refuses a file that
has it.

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
checksum = "sha256v2:..."

[[package]]
name = "local"
version = "0.1.0"
source = "path+../local"
```

`source` is `path+<path relative to the project>`, `git+<url>#<commit>`, or
`registry+<index url>#<index commit>`; a pinned git dependency adds its
reference before the commit: `git+<url>?tag=v2.0.0#<commit>` or
`git+<url>?rev=4f2a9c1#<commit>`. A `folder` comes first, with the characters
that a URL reserves escaped: `git+<url>?folder=libs/marks#<commit>` or
`git+<url>?folder=libs/marks&tag=v2.0.0#<commit>`. A registry package also has
`repository = "<git url>#<commit>"`, so the lock pins the index, its commit,
the package commit, and the checksum. Before a locked registry package is
fetched, and for every locked registry package in `sigil fetch`, the index
file is read at the locked index commit, and it must list the locked version
with the same repository, commit, and checksum; otherwise "sigil.lock does not
match the index" (E0342) fails the command, so an edited lock cannot redirect a
package to another repository. Offline resolution trusts the lock. `checksum`
is `sha256v2:` and the SHA-256 of the package's file tree, without `.git`; with
a `folder` these are only the files of that folder, with paths that start there, so
a change elsewhere in the repository keeps the checksum. The hash takes, for
each entry in path order, the length of its relative POSIX path (4 bytes, big
endian), the path, its kind and mode (`F644`, `F755`, or `L000` for a
symlink), and the SHA-256 of its content or link target. Every field has a
fixed length or a length prefix, so two different trees never hash the same
bytes. The earlier `sha256:` checksum left out the mode; a git entry locked
with it is reported offline with "run `sigil fetch` to lock it again", and
online resolution computes the new checksum at the locked commit. Path
dependencies have no checksum. A lock entry must have a full commit and a
`sha256v2:` checksum of 64 hex digits, so no lock entry can name a path outside
the cache; a registry entry needs a release version and a `repository` whose
URL follows the git URL rules.

### Cache and git

Fetched packages live in `$XDG_CACHE_HOME/sigil`, or `~/.cache/sigil` when the
variable is unset: `git/<hash of the URL>` holds a bare mirror of each
repository, and `src/<checksum>` the files of one commit, written into `tmp/`
and renamed into place. The files are the bytes the commit stores, read with
`git ls-tree` and `git cat-file`: no `.gitattributes` conversion, `export-subst`,
or filter runs, so the checksum does not depend on the machine or on later
tags. A path with `.`, `..`, or `.git` parts, a path under a symlink, and a
symlink that leaves the package are refused. With a `folder`, only the files of
that folder are written, and the folder is the package: a symlink to another
part of the repository leaves it. The folder itself must be a folder of the
commit, not a file, a submodule, or a symlink, and no part of its path may be a
symlink. A fetched tree whose checksum
differs from the lock fails the command. Online resolution hashes a cached
tree again each time it uses it, so a file changed in the cache fails the
command and names the folder to delete; offline resolution (`check`, the
compile step) trusts the cache, because the editor runs it on every
keystroke.

The system `git` runs with a list of arguments, never through a shell, with
`--` or `--end-of-options` before every URL and revision, with
`GIT_TERMINAL_PROMPT=0`, with ssh in batch mode unless the user sets
`GIT_SSH_COMMAND` or `GIT_SSH`, with the `ext` and `fd` transports turned off,
and without following HTTP redirects, which could lead to another host or to
plain `http`. A
git URL may use `https`, `ssh`, or `file`, the `user@host:path` form, or an
absolute path. `http://` and `git://` are refused with E0345: they are neither
encrypted nor authenticated, so anyone on the network path could replace the
code. A URL that holds credentials (`user:password@`, or any user name in an
`https` URL, which is how tokens are passed) is E0345 too, and so is a URL
with a query (`?`) or fragment (`#`), where tokens are also passed: git's
credential helpers and ssh keys authenticate instead, so no secret reaches
`sigil.toml` or `sigil.lock`. These checks come first, and no message repeats
the user part of a URL. A URL may not start with `-` or contain `::` or spaces. A `tag`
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
is a runnable project with a path dependency. `sigil add json --version
'^0.5'` adds a registry dependency. `sigilc` remains for the editor.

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
- Find the package of a git repository by its name, as cargo does, without
  `folder`. Rejected: every manifest of the repository would have to be read, and two of
  them can have one name. The path says which files are fetched.
- Allow a symlink from a package's folder to another part of its repository.
  Rejected: the target is not in the checksum, so it could change without notice.
- Make single-file scripts a separate language mode. Rejected; scripts should
  use the same parser and compiler pipeline as project files.

## Resolved questions

- Resolved: the registry is a git index pointing at git repositories, not a
  static-file index with `.tar.gz` archives. A git index needs no server, keeps
  history and review in git, and reuses the git fetching and checksum of git
  dependencies, so no archive format is needed.
- Resolved: a published version is yanked with a mark in the index (see
  Registry), never removed, so lock files that name it keep working.
- Resolved: lock files are TOML written by a compiler-owned emitter.
- Resolved: the first part of an import names a package (see Import mapping).

## Status

Implemented:

- The `sigil` command with `run`, `build`, `check`, and `test`; `sigil.toml`
  discovery and the project module root.
- `[dependencies]` with path and git sources, version ranges against `vX.Y.Z`
  tags, `tag`, `rev`, and `folder`; the import mapping and its E0339-E0343 diagnostics.
- Git URL rules: `http://`, `git://`, and credentials in a URL are E0345.
- Registry dependencies through git indexes: the default index from the user
  configuration, `[registries]`, and `registry = "name"`, locked with the index
  commit, package commit, and checksum.
- `sigil publish` into a local clone of an index, with `--yank` and `--unyank`.
- `sigil.lock`, the content-addressed cache, verified when online resolution
  uses it, and offline `--check`.
- `sigil new`, `lint` (SEP-036), `fetch`, `add`, `remove`, `update`, and
  `tree`; `fetch --locked`; `build`, `run`, and `test` fetch before they compile.
- The build cache.
- Workspaces.
- Script dependency blocks, and entry files without `main`.

Left for proposals of their own: remote `sigil exec`, and publishing a package
that is not at the top of its repository.

## See also

- [Modules and Imports](013-modules.md)
- [Built-in Formatter](035-formatter.md)
- [Built-in Test Runner](037-test-runner.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded the module dependency and linked the formatter, linter and test runner used
  in package workflows.

### Update — 2026-12-30

- Renamed the section of settled questions.
