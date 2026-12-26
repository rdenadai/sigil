"""Bootstrap the Sigil compiler with the Python compiler and LLVM."""

from argparse import ArgumentParser
from filecmp import cmp
from pathlib import Path
import os
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from src.cli.toolchain import LinkOptions
from src.main import link_program
from src.module_graph import STD_MODULE_ROOT
from src.runtime_sources import RuntimeParts

SOURCES = Path(__file__).resolve().parents[1] / "compiler" / "sigil"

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


def prepare_sources(destination: Path, *, llvm: bool = False) -> None:
    for stage in sorted(SOURCES.iterdir()):
        if stage.name == "codegen" and not llvm:
            shutil.copyfile(stage / "codegen_errors.sl", destination / "codegen_errors.sl")
            shutil.copyfile(SOURCES / "driver" / "codegen_driver.sl.inc", destination / "codegen_driver.sl")
            continue
        for path in sorted(stage.iterdir()):
            if path.is_file() and path.suffix == ".sl":
                shutil.copyfile(path, destination / path.name)
            elif path.is_dir():
                fragments = sorted(path.glob("*.sl.inc"))
                if fragments:
                    (destination / f"{path.name}.sl").write_bytes(
                        b"\n".join(fragment.read_bytes() for fragment in fragments)
                    )
    if llvm:
        bundle_standard_sources(destination)


def _llvm_link_args(library: Path, *, self_host: bool) -> tuple[str, ...]:
    if self_host and sys.platform.startswith(("linux", "darwin")):
        # The selected library may be installed outside the loader's default search path.
        return str(library), "-Xlinker", "-rpath", "-Xlinker", str(library.parent)
    return (str(library),)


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

    # The driver reads files and environment variables and runs an async main on libuv.
    parts = RuntimeParts(async_runtime=True, event_loop=True, environment=True, optimize=True)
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
    parser.add_argument("--unoptimized", action="store_true", help="Build stage 1 without the LLVM optimization pass")
    parser.add_argument("--llvm-library", type=Path, help="Link a shared LLVM library into the experimental backend")
    parser.add_argument("--self-host", action="store_true", help="Build and verify stage 2 with the Sigil compiler")
    args = parser.parse_args()
    if args.self_host and args.llvm_library is None:
        parser.error("--self-host requires --llvm-library")

    output = args.output.absolute()
    build_env = os.environ.copy()
    build_env.pop("SIGIL_NATIVE_FRONTEND", None)
    options = [] if args.unoptimized else ["--optimize"]
    llvm_args: tuple[str, ...] = ()
    if args.llvm_library is not None:
        if platform.machine().lower() not in {"x86_64", "amd64"}:
            parser.error("the experimental LLVM backend targets x86-64")
        try:
            library = args.llvm_library.resolve(strict=True)
        except OSError as error:
            parser.error(str(error))
        llvm_args = _llvm_link_args(library, self_host=args.self_host)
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
            artifact.replace(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
