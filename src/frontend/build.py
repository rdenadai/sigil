"""Bootstrap the Sigil compiler with the Python compiler and LLVM."""

from argparse import ArgumentParser
from collections.abc import Iterator
from filecmp import cmp
from pathlib import Path
import os
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib

from src.analyzer.c_symbols import C_HEADER_WORDS, RESERVED_C_SYMBOLS
from src.cli.toolchain import LinkOptions, archive_command
from src.main import c_compiler, link_program, run_command
from src.module_graph import STD_MODULE_ROOT
from src.runtime_sources import RuntimeParts

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "src" / "compiler" / "sigil"
FRAGMENTS = "[0-9]*.sl.inc"

_SOURCE_ESCAPE = str.maketrans({"\\": r"\\", "'": r"\'", "\n": r"\n", "\r": r"\r", "\t": r"\t", "\0": r"\0"})


def bundle_standard_sources(destination: Path) -> None:
    """Embed the same standard module sources that the Python compiler loads."""
    lines = ["export fn standard_source(name: string) -> Option[string]:", "    return match name:"]
    for path in sorted(STD_MODULE_ROOT.rglob("*.sl")):
        parts = path.relative_to(STD_MODULE_ROOT).with_suffix("").parts
        name = ".".join(("std", *parts))
        source = path.read_bytes().decode("utf-8").translate(_SOURCE_ESCAPE)
        lines.append(f"        '{name}' => '{source}'")
    lines.append("        _ => None")
    (destination / "codegen_stdlib.sl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def bundle_version(destination: Path) -> None:
    """Embed the version of pyproject.toml and the source commit that the build script names."""
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    revision = os.environ.get("SIGIL_SOURCE_REVISION", "unknown")
    (destination / "version_info.sl").write_text(
        f"export fn compiler_version() -> string:\n    return '{version.translate(_SOURCE_ESCAPE)}'\n\n"
        f"export fn source_revision() -> string:\n    return '{revision.translate(_SOURCE_ESCAPE)}'\n",
        encoding="utf-8",
    )


def checkout_revision() -> str:
    """The commit of the checkout, marked when the compiler sources differ from it."""
    git = shutil.which("git")
    if git is None or not (ROOT / ".git").exists():
        return "unknown"
    head = subprocess.run([git, "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False)
    changed = subprocess.run(
        [git, "status", "--porcelain", "--", "src", "pyproject.toml"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if head.returncode or changed.returncode:
        return "unknown"
    return head.stdout.strip() + ("-dirty" if changed.stdout else "")


def module_sources(folder: Path) -> Iterator[tuple[Path, list[Path]]]:
    """Each module below a stage: a `.sl` file, or a folder that holds numbered fragments.

    Other folders only group modules by domain. A module folder can group its fragments in the same way:
    their file names give the order.
    """
    for path in sorted(folder.iterdir()):
        if path.is_file():
            if path.suffix == ".sl":
                yield path, [path]
        elif any(path.glob(FRAGMENTS)):
            yield path, sorted(path.rglob(FRAGMENTS), key=lambda fragment: fragment.name)
        else:
            yield from module_sources(path)


def prepare_sources(destination: Path, *, llvm: bool = False) -> None:
    for stage in sorted(entry for entry in SOURCES.iterdir() if entry.is_dir()):
        if stage.name == "codegen" and not llvm:
            shutil.copyfile(stage / "codegen_errors.sl", destination / "codegen_errors.sl")
            shutil.copyfile(SOURCES / "driver" / "native" / "codegen_driver.sl.inc", destination / "codegen_driver.sl")
            continue
        for module, sources in module_sources(stage):
            # These modules have a stub next to them for the builds that cannot link them.
            if module.stem in {"native_build", "package_git_tree", "package_git_fetch"} and (
                not llvm or not sys.platform.startswith("linux")
            ):
                sources = [module.with_name(f"{module.stem}.sl.inc")]
            (destination / f"{module.stem}.sl").write_bytes(b"\n".join(source.read_bytes() for source in sources))
    bundle_standard_sources(destination)
    bundle_version(destination)
    runtime_names = " ".join(sorted(set(RESERVED_C_SYMBOLS) | {"sched_yield"}))
    header_words = " ".join(sorted(C_HEADER_WORDS))
    (destination / "analyzer_c_names.sl").write_text(
        f"export fn c_runtime_names() -> string:\n    return ' {runtime_names} '\n\n"
        f"export fn c_header_names() -> string:\n    return ' {header_words} '\n",
        encoding="utf-8",
    )


def _llvm_link_args(library: Path, *, embed_search_path: bool) -> tuple[str, ...]:
    if embed_search_path and sys.platform.startswith(("linux", "darwin")):
        # The selected library may be installed outside the loader's default search path.
        return str(library), "-Xlinker", "-rpath", "-Xlinker", str(library.parent)
    return (str(library),)


def build_runtime_archive(destination: Path, build_dir: Path) -> None:
    """Package the runtime once, so the native driver needs only a linker for application builds."""
    from src.runtime_build import cached_runtime_inputs, link_with_runtime

    compiler = c_compiler()
    parts = RuntimeParts(
        async_runtime=True,
        event_loop=True,
        tls=True,
        files=True,
        environment=True,
        shared_memory=True,
        digests=True,
        passwords=True,
        gzip=True,
        sqlite=True,
        workers=True,
        matrices=True,
        patterns=True,
        test_objects=True,
        properties=True,
        generators=True,
        platform_helpers=True,
        optimize=True,
    )
    sources, cflags, _ = parts.sources(compiler)
    objects = cached_runtime_inputs(sources, build_dir, compiler, run_command, cflags=cflags)
    if any(Path(path).suffix != ".o" for path in objects):
        raise OSError("a C compiler is required to package the native runtime")
    # ar keeps the members of an existing archive, and an old object with a hash name would stay linkable.
    destination.unlink(missing_ok=True)
    link_with_runtime(archive_command(compiler, objects, str(destination)), objects, run_command)


def _self_host(source: Path, stage_one: Path, llvm_args: tuple[str, ...], build_env: dict[str, str]) -> Path | None:
    """Build stage 2 and require it to reproduce the object with the same inputs."""
    build_dir = stage_one.parent
    stage_two = stage_one.with_stem("sigil-stage-two")
    stage_two_object = build_dir / "sigil-stage-two.o"
    stage_three_object = build_dir / "sigil-stage-three.o"
    native_env = build_env | {"PATH": ""}

    print("Building stage 2 from Sigil sources", flush=True)
    if subprocess.run(
        [stage_one, "compile-object", "frontend.sl", stage_two_object], cwd=source, env=native_env, check=False
    ).returncode:
        print("Stage 1 could not build stage 2.", file=sys.stderr)
        return None

    # The driver uses libuv, environment variables and the regex parser for source patterns. Its comptime evaluation
    # calls the matrices, files, digests and passwords of the standard library.
    parts = RuntimeParts(
        async_runtime=True,
        event_loop=True,
        environment=True,
        patterns=True,
        matrices=True,
        files=True,
        digests=True,
        passwords=True,
        generators=True,
        platform_helpers=True,
        optimize=True,
    )
    if not link_program(stage_two_object, stage_two, build_dir, LinkOptions(args=llvm_args), parts):
        return None

    print("Checking the stage 2 self-build", flush=True)
    if subprocess.run(
        [stage_two, "compile-object", "frontend.sl", stage_three_object], cwd=source, env=native_env, check=False
    ).returncode:
        print("Stage 2 could not rebuild the compiler.", file=sys.stderr)
        return None
    if not cmp(stage_two_object, stage_three_object, shallow=False):
        print("Stage 2 and stage 3 produced different objects.", file=sys.stderr)
        return None
    print("Stage 2 reproduced the compiler object", flush=True)
    return stage_two


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Destination for the native executable")
    parser.add_argument("--llvm-library", type=Path, help="Link a shared LLVM library into the experimental backend")
    parser.add_argument("--self-host", action="store_true", help="Build and verify stage 2 with the Sigil compiler")
    parser.add_argument(
        "--with-runtime", action="store_true", help="Package the runtime for native build and run on Linux"
    )
    args = parser.parse_args()
    if args.self_host and args.llvm_library is None:
        parser.error("--self-host requires --llvm-library")
    if args.with_runtime and (args.llvm_library is None or not sys.platform.startswith("linux")):
        parser.error("--with-runtime requires --llvm-library on Linux")

    if "SIGIL_SOURCE_REVISION" not in os.environ:
        os.environ["SIGIL_SOURCE_REVISION"] = checkout_revision()
    output = args.output.absolute()
    build_env = os.environ.copy()
    build_env.pop("SIGIL_NATIVE_FRONTEND", None)
    # Stage 1 is never optimized: it only builds the next stage, and the reference's compile-time evaluation does not
    # finish on these sources.
    options: list[str] = []
    llvm_args: tuple[str, ...] = ()
    if args.llvm_library is not None:
        if platform.machine().lower() not in {"x86_64", "amd64"}:
            parser.error("the experimental LLVM backend targets x86-64")
        try:
            library = args.llvm_library.resolve(strict=True)
        except OSError as error:
            parser.error(str(error))
        llvm_args = _llvm_link_args(library, embed_search_path=args.self_host or args.with_runtime)
        if sys.platform.startswith("linux"):
            from src.cli.toolchain import openssl_flags

            _, openssl = openssl_flags()
            llvm_args += openssl.args
        options.extend(f"--link-arg={argument}" for argument in llvm_args)
    with TemporaryDirectory(prefix="sigil-frontend-") as workspace:
        source = Path(workspace)
        prepare_sources(source, llvm=args.llvm_library is not None)
        built = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.cli",
                "build",
                *options,
                "--build-dir",
                str(source / "build"),
                str(source / "frontend.sl"),
            ],
            env=build_env,
            check=False,
        )
        if built.returncode:
            return built.returncode
        name = "frontend.exe" if sys.platform == "win32" else "frontend"
        compiler = source / "build" / name
        if args.self_host:
            self_built = _self_host(source, compiler, llvm_args, build_env)
            if self_built is None:
                return 1
            compiler = self_built
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".sigil-frontend-", dir=output.parent) as destination:
            artifact = Path(destination) / name
            shutil.copy2(compiler, artifact)
            if args.with_runtime:
                archive = Path(destination) / "runtime.a"
                build_runtime_archive(archive, source / "build")
                archive.replace(output.with_name(f"{output.name}.runtime.a"))
            artifact.replace(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
