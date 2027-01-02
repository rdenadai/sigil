# Rebuild the native compiler

This Linux x86-64 bootstrap uses a previously built native Sigil compiler, its compatible C runtime archive, LLVM 21 and the platform C linker. Use a versioned seed obtained from a trusted build. The current seed can be produced using the stage-0 command in [native-frontend.md](../../../docs/development/native-frontend.md).

### Install the published release

```sh
bash src/compiler/bootstrap/fetch-release.sh
```

The script reads the version, URL, SHA-256 and source revision from
[release.txt](release.txt), downloads the archive over HTTPS and installs it in
`build/installed` with `install-bundle.sh`. It never replaces an installation.
`bin/sigil` and `bin/sigilc` run that directory or the one in `SIGIL_TOOLCHAIN`. The compiler supports LLVM 21 only.

### Host requirements

The Linux x86-64 compiler itself loads the LLVM 21 shared library, libuv 1
and OpenSSL 3 libcrypto in addition to the system C and math libraries.
These shared libraries must be available even for `sigil check`. The
package manager uses libcrypto for checksums. To inspect the exact shared
library names for an installed version, run `readelf -d /path/to/seed/sigil`
and check the `NEEDED` entries. The `llvm_soname` entry in `BUILD-INFO`
identifies the required LLVM ABI.

Building executables also requires the platform C compiler and linker.
The [native linker](../../../docs/development/native-frontend.md#build-and-run-executables)
selects libraries for each generated program independently.

### Rebuild from source

To build a fresh runtime archive on Linux, install the development headers for libuv, OpenSSL 3, SQLite and zlib. The archive step uses the platform C compiler and archiver. Set `SIGIL_RUNTIME_JOBS` to control its parallel jobs.

```sh
bash src/compiler/bootstrap/build-runtime.sh "$PWD" /path/to/new-runtime.a
```

Pass the new archive to the rebuild command if it is compatible with the seed. The runtime source list is checked against the stage-0 archive during the test suite.

Run from the repository root. The output directory must be new.

```sh
bash src/compiler/bootstrap/rebuild.sh "$PWD" /path/to/seed/sigil /path/to/seed/sigil.runtime.a \
    /path/to/libLLVM.so /path/to/new-install
```

The seed builds the Sigil source preparer. The preparer combines the compiler fragments and embeds the standard-library sources in a private directory. The seed builds stage 1 from that snapshot, and stage 1 builds stage 2. Both rebuilt compilers then emit an object from the same snapshot with an empty PATH. After the objects match, the output directory receives the stage 2 compiler and its runtime archive.

The seed must be able to compile the current source and use the selected runtime archive. The isolated validation runs a program with the installed seed and its bundled runtime before rebuilding the runtime from source.

Append `--portable` to omit the build machine's LLVM directory from the installed executable. The two bootstrap stages find the selected LLVM library during the build. The installed compiler uses the system library search path, so the target machine must supply the same LLVM shared-library ABI. If LLVM is installed in a private directory, include that directory in `LD_LIBRARY_PATH` when running the installed compiler.

The installed compiler reports what it was built from.

```sh
$ sigil --version
sigil 0.3.0
commit: 0123456789abcdef0123456789abcdef01234567
LLVM: 21.1.8
```

The version comes from `pyproject.toml`, the only place that states it. The
source preparer embeds it with the commit named by `SIGIL_SOURCE_REVISION`.
`rebuild.sh` and the stage-0 bootstrap read the commit of the checkout when
the variable is unset, and add `-dirty` when `src` or `pyproject.toml` differ
from it. A source tree without `.git` reports `unknown` unless the caller
sets the variable, as `validate.sh` does. The LLVM line is the version of
the shared library that the running compiler loaded. `sigilc --version`
prints the same with its own name.

A portable install can be packaged with GNU tar, gzip, and binutils. Pass the source commit and timestamp followed by the output file. For a release, include the source revision and archive digest of the verified seed. The five-argument form remains available for a local build without a seed archive.

```sh
revision=$(git rev-parse HEAD)
epoch=$(git show -s --format=%ct "$revision")
bash src/compiler/bootstrap/bundle.sh "$PWD" /path/to/new-install \
    "$revision" "$epoch" ./sigil-linux-x86_64.tar.gz "$trusted_revision" "$trusted_sha256"
```

The checksummed `BUILD-INFO` file records the target, LLVM shared library name
and source revision. The isolated validation always includes `seed_revision` and
`seed_sha256` and checks them after installation. Older seeds without these
fields remain usable. The installer checks the compiler's ELF architecture
and LLVM 21 dependency even for those archives.

Install a versioned seed from a new archive using the SHA-256 and source commit pinned by the trusted build or release metadata.

```sh
bash src/compiler/bootstrap/install-bundle.sh ./sigil-linux-x86_64.tar.gz \
    "$trusted_sha256" "$trusted_revision" /path/to/seed
```

The installer verifies the archive digest, the source commit, and the checksums for the compiler, C runtime archive, license, and build information. It keeps `sigil.runtime.a` alongside `sigil`. Bundles built by a compiler with the legacy command also install `sigilc` beside it. Use `sigilc --check --format=json file.sl` for the editor protocol, or `sigilc file.sl --run -- arguments` for the traditional run form. The host supplies the native shared libraries and platform linker used by the compiler and generated programs.

### Validate a distribution without Python

Use the pinned seed archive and a Linux x86-64 toolchain on PATH. The toolchain
supplies Bash, Git, the C compiler and linker, binutils, pkg-config, and the
archive utilities. Keep Python, uv, and pytest outside this PATH.

```sh
bash src/compiler/bootstrap/validate.sh "$PWD" /path/to/seed.tar.gz \
    "$trusted_sha256" "$trusted_revision" /path/to/libLLVM.so /path/to/new-validation
```

The command archives the current Git commit, verifies the seed, rebuilds the C
runtime, and compares the objects emitted by the two native compiler stages.
It then packs the same compiler twice, compares the bundles, and installs the
validated archive. It rejects a mismatched digest, an incorrect source
revision and attempts to replace either installation. It runs a program with
the new installation, switches to the seed via `SIGIL_TOOLCHAIN`, then
switches back. Each invocation uses its own cache and build directory.
The installed compiler runs the frontend smoke tests, the
GADT diagnostic corpus, a seeded property-test suite, the documented examples
and diagnostics, and the benchmark workloads. The examples and benchmarks run
in both build modes. The package checks cover locked dependencies, formatting,
linting, dependency edits and rollback, and publishing to a local Git index.
The native CI job includes Z3 to verify a safe sum and check an overflow
counterexample. Local validation without Z3 reports those two checks as
skipped. Both environments check the missing-solver diagnostic in isolation.
The examples that spawn subprocesses use
the platform tools `kill`, `openssl`, `printf`, `sh`, and `wc`.
The validation output directory retains the release and the installed compiler
for inspection.

The **Sigil native bootstrap** workflow runs the same validation with a trusted
seed URL, SHA-256, and source commit supplied when the workflow is started.
For pull requests targeting `main`, set the Forgejo repository variables
`SIGIL_SEED_URL`, `SIGIL_SEED_SHA256` and `SIGIL_SEED_REVISION` to pin an
approved release. Use a public HTTPS URL without credentials. A partial
configuration fails. With no variables the job is skipped and cannot count
as evidence for promoting the compiler. Keep the pin independent of PR files.

### Publish a release

The release of the compiler is published here, on the Forgejo, and it is the
Linux x86-64 build of the compiler. A tag of the form `vX.Y.Z` asks the
**Release** workflow (`.forgejo/workflows/release.yml`) to build the compiler,
to package it with its runtime and to publish the release with its
checksums.

The workflow builds the compiler twice, as the nightly bundle of the CI does:
the seed with the reference compiler, and the release with the seed itself,
so the archive does not carry the reference. It installs the archive, runs a
program and the [downstream checks](test-installed.sh) with it before
publishing it. The release carries `sigil-linux-x86_64.tar.gz`,
`install-bundle.sh` and `SHA256SUMS`.

The tag without its leading `v` must be the version that `sigil --version`
prints, which is the one in `pyproject.toml`. A release that already has
assets is never changed, because [release.txt](release.txt) pins their
SHA-256; a release without assets is completed. After an upload that stopped
half way, delete the assets by hand or publish under a new tag.

The workflow publishes with `secrets.SIGIL_FORGEJO_TOKEN` when the repository
has one, and otherwise with `secrets.GITHUB_TOKEN`, which the runner
provides.

The job ends by printing the values that [release.txt](release.txt) carries,
so the next build of the compiler installs the release just published:

```
version=vX.Y.Z
url=https://git.rdenadai.dev/rdenadai/sigil/releases/download/vX.Y.Z/sigil-linux-x86_64.tar.gz
sha256=<the digest of the archive>
revision=<the commit of the tag>
```
