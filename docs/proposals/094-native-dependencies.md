---
sep: 094
status: proposed
proposed: 2026-12-26
approved:
implemented:
superseded-by:
---

# External Native Dependencies

> **Status:** proposed. Tracks [#668](https://git.rdenadai.dev/rdenadai/sigil/issues/668).

## Motivation

The compiler builds native programs with external tools and libraries. Today
OpenSSL uses `pkg-config` and a dedicated diagnostic, SQLite and zlib check
headers in C, and libuv and SQLite also try the default linker paths. A user
may see a clear message for one missing dependency and a raw tool error for
another. Fourier transforms, BLAS and LAPACK will add more integrations.

Provide a common internal interface for these integrations and clear messages
that explain which feature needs which dependency and how to proceed. Users
should be able to build a program using the features they have installed.

## Scope

The build driver selects dependencies from the actual compilation and runtime
requirements. Its registry describes native libraries and tools used by the
compiler and standard library. Provider-specific adapters supply discovery and
version checks. The registry is an internal compiler interface, not a public
Sigil package or a requirement for packages written in Sigil to register
arbitrary system libraries.

Initial integrations cover the existing C toolchain, LLVM tools, libuv,
SQLite, zlib, OpenSSL and optional verification solvers. Their stages differ:
solvers are executables, while libraries can require headers, linker inputs,
and shared libraries at runtime. FFTW, BLAS and LAPACK use the same contract
when introduced by [#665](https://git.rdenadai.dev/rdenadai/sigil/issues/665),
[#666](https://git.rdenadai.dev/rdenadai/sigil/issues/666) and
[#667](https://git.rdenadai.dev/rdenadai/sigil/issues/667). Complex matrix
support is tracked by [#664](https://git.rdenadai.dev/rdenadai/sigil/issues/664).

## Proposed interface

Names here illustrate the contract and do not prescribe a public API or a
specific implementation language.

- A dependency descriptor identifies the feature, dependency, supported
  providers, relevant build and target platforms, minimum version or ABI,
  required headers, symbols or tools, and installation and configuration help.
- A discovery request supplies the target, compiler, explicit search options,
  selected feature and stage. A provider adapter returns resolved compiler and
  linker arguments, library identity and version when known, and the evidence
  used to find them.
- A failed discovery returns a structured category, feature and dependency,
  stage, expected requirement, evidence and actionable help. Categories include
  missing tool, header or library, incompatible version or ABI, unsupported
  target, and a failed or inconclusive probe. Preserve the underlying compiler
  or linker message when it helps explain the failure.
- `pkg-config` can supply flags when available. A missing `.pc` file does not
  prove that a library is absent. Support explicit paths and the compiler's
  standard search paths. Document precedence and provider selection before
  accepting the SEP.

The same dependency may be required by multiple features. Resolve it once per
appropriate build context, retain all reasons, and report the relevant ones.
Cache results only with enough information to notice changes to the target,
toolchain, options, environment and installed dependencies. Stale cache entries
must not make an unusable build appear usable.

### Candidate data types

The following declarations are language-neutral pseudocode for the compiler's
internal interface. Names and details are proposed for review. They do not add
types to the Sigil standard library or establish a third-party plugin API.

```text
enum DependencyStage { Tool, Compile, Link, Runtime }
enum FailureKind {
    MissingTool, MissingHeader, MissingLibrary, MissingSymbol,
    IncompatibleVersion, IncompatibleAbi, UnsupportedTarget, ProbeFailed
}

DependencySpec {
    id: string
    name: string
    providers: list[ProviderSpec]
    stages: list[DependencyStage]
    requirement: Requirement
    help: HelpByPlatform
    license: LicenseInfo
}

DependencyRequest {
    dependency: DependencySpec
    required_by: list[FeatureUse]
    stage: DependencyStage
    context: BuildContext
}

BuildContext {
    host: Platform
    target: Target
    compiler: Toolchain
    search: SearchOptions
    environment: EnvironmentSnapshot
}

ResolvedDependency {
    dependency: string
    provider: string
    version: Option[string]
    compile_args: list[string]
    link_args: list[string]
    runtime_requirements: list[RuntimeRequirement]
    evidence: list[DiscoveryEvidence]
}

DependencyFailure {
    kind: FailureKind
    dependency: string
    required_by: list[FeatureUse]
    stage: DependencyStage
    expected: Requirement
    evidence: list[DiscoveryEvidence]
    cause: Option[ToolFailure]
    help: list[HelpItem]
}
```

- `ProviderSpec` describes a specific implementation and its discovery rules,
  such as OpenBLAS for a BLAS requirement. A `Requirement` describes the
  applicable version, headers, symbols and ABI, including integer width where
  relevant. Providers may have different package and ABI conventions.
- `FeatureUse` identifies the standard-library feature or compiler operation
  that caused the requirement, with an optional source location. `SearchOptions`
  holds user-supplied tool, include and library paths and provider selection.
  `EnvironmentSnapshot` includes only the environment values that affect
  discovery. `DiscoveryEvidence` records checks attempted and their outcome.
- A `RuntimeRequirement` describes a library needed by the generated program
  and its linkage or loading mode. It does not assert that a dynamic library
  will be present on another machine. `HelpItem` may be installation guidance,
  a configuration example, documentation, or license information. `LicenseInfo`
  records a reference and distribution notes for the selected provider.
- Arguments are lists of individual arguments. The driver passes them directly
  to tools without assembling a shell command. A missing version is unknown,
  not evidence that a version requirement has been satisfied.

### Candidate operations

```text
requirements(program, operation, context) -> list[DependencyRequest]
discover(request) -> Result[ResolvedDependency, DependencyFailure]
discover_all(requests) -> Result[list[ResolvedDependency], list[DependencyFailure]]
render_text(failure, platform) -> string
render_structured(failure, schema_version) -> Diagnostic
```

- `requirements` receives the compiler's selected runtime components and the
  requested operation. It groups repeated dependencies while preserving the
  features that require each one. A `check` that does not link does not request
  a link-only library. If compile-time execution or verification itself needs a
  tool, that operation requests the tool explicitly.
- `discover` checks one request using its provider adapters, performs the
  necessary stage-appropriate probes and returns either usable arguments with
  evidence or a failure. `discover_all` collects failures for independent
  requirements. It does not publish a partially linked executable on failure.
- `render_text` and `render_structured` translate the same failure information.
  The latter integrates with existing diagnostic envelopes only after their
  version and compatibility rules are decided. Neither renderer performs
  discovery, downloads software or installs a package.

A provider adapter has the following responsibilities:

```text
provider.discover(spec, context, stage) -> Result[ProviderCandidate, DiscoveryFailure]
provider.probe(candidate, requirement, context, stage) -> ProbeResult
```

`discover` finds candidates from configured paths, metadata and the toolchain's
paths. `probe` verifies the relevant properties, distinguishing a failed probe
from a definite missing component. A `ProbeResult` carries the evidence and any
tool failure. The driver coordinates adapters and decides whether a candidate
satisfies the request. Concrete adapter interfaces and search precedence remain
subject to review.

### Example dependency registration

These examples illustrate the data passed by the built-in integrations. Package
names, providers, flags and versions must be verified for each platform.

```text
sqlite = DependencySpec(
    id = "sqlite", name = "SQLite",
    providers = [system_library("sqlite3")],
    stages = [Compile, Link, Runtime],
    requirement = version_at_least("3.37") + header("sqlite3.h"),
    help = platform_help("SQLite installation guide"),
    license = license_reference("SQLite")
)

request = DependencyRequest(
    dependency = sqlite,
    required_by = [feature("std.data.sqlite")],
    stage = Link,
    context = current_build
)
result = discover(request)
```

When metadata and the toolchain establish a compatible SQLite installation,
`result` contains the selected provider, version if known, compile and link
arguments and evidence. When a required header is confirmed absent, it contains
`MissingHeader` and platform-specific help. If a linker probe fails for an
unknown reason, it contains `ProbeFailed` and the original tool output.

```text
requirements(program_using_tls, Build, context)
    -> [request("openssl", Compile), request("openssl", Link), ...]
requirements(simple_program, Build, context)
    -> []  # no optional standard-library native dependency requested
requirements(program_using_fft, Build, context)
    -> [request("fftw", Compile), request("fftw", Link), ...]
```

The examples omit the base compiler toolchain requests. FFTW registration is a
future integration subject to #665's licensing and distribution decision. BLAS
and LAPACK adapters must specify their selected provider and compatible ABI;
finding a library filename alone is insufficient evidence.

## User experience

Example text for a missing SQLite header on Debian or Ubuntu:

```text
error: std.data.sqlite needs SQLite 3.37 or later to build
  missing: sqlite3.h
  install: sudo apt install libsqlite3-dev
  help: https://git.rdenadai.dev/rdenadai/sigil/src/branch/main/docs/lang/std/data/sqlite.md
```

For an incompatible provider and an inconclusive link check, the messages
distinguish the causes:

```text
error: std.data.sqlite needs SQLite 3.37 or later to build
  found: SQLite 3.35 in /opt/sqlite
  help: install a supported SQLite development package or configure its path

error: could not verify the BLAS library required by std.numbers.linalg
  stage: link
  cause: linker did not find symbol cblas_dgemm
  help: check the selected BLAS provider, its C interface and library paths
```

The following is an illustrative structured diagnostic payload, not an
existing CLI response or a commitment to a new JSON envelope:

```json
{
  "kind": "MissingHeader",
  "dependency": "sqlite",
  "required_by": [{"feature": "std.data.sqlite", "location": null}],
  "stage": "Compile",
  "expected": {"header": "sqlite3.h", "version": ">=3.37"},
  "evidence": [{"check": "header", "value": "sqlite3.h", "result": "missing"}],
  "cause": null,
  "help": [{"kind": "install", "text": "sudo apt install libsqlite3-dev"}]
}
```

For example, running `sigil build app.sl` for a SQLite program would discover
the SQLite and libuv requirements and either pass their resolved flags to the
compiler and linker or report the applicable failures. Running `sigil check
app.sl` checks source without requesting those link-only dependencies. The
failure is reported before publishing a new executable. Running the completed
executable on another machine still depends on how its libraries were linked.

The actual recommendation depends on the detected platform. If the platform is
unknown, point to documentation and configuration rather than guessing a package
manager. Include a path or source location when one is available and meaningful.
Commands remain suggestions and are never run automatically.

An installed library with an incompatible version or ABI gets a different
message from a missing library. If a check cannot determine the cause, say so
and retain the tool output rather than claiming that installation will fix it.
Structured diagnostics, where already supported, carry the same cause, feature,
requirement and help as text. Their schema and versioning need an explicit
compatibility decision before implementation.

## Stages and guarantees

- Resolve only requirements needed by the requested operation. `sigil check`
  continues to analyze without linking. Do not require an unused SQLite, FFTW,
  BLAS or LAPACK installation for an ordinary program.
- A dependency that is needed during compilation must have the necessary
  headers, symbols and compatible ABI. Use a targeted compile or link probe
  when metadata alone cannot establish compatibility. Avoid running a target
  binary during cross compilation. Probe only when needed and report failures
  distinctly from missing packages.
- A successful build can still require a shared library when the resulting
  executable starts. Document which dependencies are linked dynamically and
  how to distribute or install them. A system loader failure before Sigil code
  starts cannot be translated by the program. For libraries loaded explicitly
  during execution, translate the failure into the relevant typed runtime
  error and retain the cause.
- Keep explicit link flags and existing package workflows working. Account for
  static libraries, shared libraries, runtime archive caching, platform-specific
  flags, paths containing spaces and concurrent builds.
- Compilation, linking and dependency loading must not silently download or
  install software. Installation guidance and packaging choices are documented.

## Licensing

Sigil is MIT licensed. External dependencies keep their own licenses. Document
which libraries are needed by each feature and how the chosen distribution and
linking model affects users. FFTW is offered under GPL version 2 or later and
under commercial terms. The FFTW issue must record a licensing and distribution
decision and communicate the implications for compiler distributions and
generated programs before shipping. This SEP does not determine those legal
implications. See the [FFTW license](https://www.fftw.org/fftw3_doc/License-and-Copyright.html).

## Validation and rollout

1. Inventory existing dependency triggers, current diagnostic formats and
   platform behavior. Specify stable structured errors and preserve useful
   details from existing commands.
2. Implement the common discovery interface and migrate existing integrations
   incrementally. Test a program using each feature and an unrelated program
   with the dependency absent. Exercise missing tools, headers, libraries,
   metadata, wrong versions, custom paths, cache changes and cross targets.
3. Add unit tests for provider adapters and end-to-end builds for representative
   cases, including compile and linker failures and runtime loading where
   applicable. Validate text and JSON diagnostics, exit status and suggestions
   on supported platforms.
4. Document the dependency table, installation, troubleshooting, distribution
   and license details. Integrate FFTW, BLAS and LAPACK through this contract.
   Port the interface to the self-hosted compiler tracked in #466 when that
   migration resumes.

## Decisions for review

- Exact precedence of explicit flags, environment, `pkg-config` and default
  compiler paths, including cross-compilation configuration.
- Stable diagnostic codes and whether existing JSON envelopes need a versioned
  extension. Specify compatibility for editors and automation.
- Provider selection, minimum versions, ABI checks and platform-specific
  packaging for each new integration. Record the FFTW licensing decision in
  #665.
- Scope and invalidation of discovery caches, and whether a separate diagnostic
  command would add enough value to justify its public surface.

## See also

- [SEP-059: Numeric Matrices](059-numeric-matrices.md)
- [SEP-089: Linear Algebra](089-linear-algebra.md)
- [SEP index](README.md)
