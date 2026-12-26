"""Bootstrap the Sigil frontend with the installed compiler and LLVM."""

from argparse import ArgumentParser
from pathlib import Path
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

SOURCES = Path(__file__).resolve().parents[1] / "compiler" / "sigil"


def prepare_sources(destination: Path) -> None:
    for stage in sorted(SOURCES.iterdir()):
        for path in sorted(stage.iterdir()):
            if path.is_file() and path.suffix == ".sl":
                shutil.copyfile(path, destination / path.name)
            elif path.is_dir():
                fragments = sorted(path.glob("*.sl.inc"))
                if fragments:
                    (destination / f"{path.name}.sl").write_bytes(
                        b"\n".join(fragment.read_bytes() for fragment in fragments)
                    )


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Destination for the native frontend executable")
    parser.add_argument("--unoptimized", action="store_true", help="Skip the LLVM optimization pass")
    args = parser.parse_args()

    output = args.output.absolute()
    build_env = os.environ.copy()
    build_env.pop("SIGIL_NATIVE_FRONTEND", None)
    options = [] if args.unoptimized else ["--optimize"]
    with TemporaryDirectory(prefix="sigil-frontend-") as workspace:
        source = Path(workspace)
        prepare_sources(source)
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
