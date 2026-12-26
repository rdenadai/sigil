"""Bootstrap the Sigil frontend with the installed compiler and LLVM."""

from argparse import ArgumentParser
from pathlib import Path
import os
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from src.module_graph import STD_MODULE_ROOT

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


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Destination for the native frontend executable")
    parser.add_argument("--unoptimized", action="store_true", help="Skip the LLVM optimization pass")
    parser.add_argument("--llvm-library", type=Path, help="Link a shared LLVM library into the experimental backend")
    args = parser.parse_args()

    output = args.output.absolute()
    build_env = os.environ.copy()
    build_env.pop("SIGIL_NATIVE_FRONTEND", None)
    options = [] if args.unoptimized else ["--optimize"]
    if args.llvm_library is not None:
        if platform.machine().lower() not in {"x86_64", "amd64"}:
            parser.error("the experimental LLVM backend targets x86-64")
        options.append(f"--link-arg={args.llvm_library.resolve(strict=True)}")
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
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".sigil-frontend-", dir=output.parent) as destination:
            artifact = Path(destination) / name
            shutil.copy2(source / "build" / name, artifact)
            artifact.replace(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
