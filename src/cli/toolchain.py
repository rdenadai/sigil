"""Link-step commands for the C toolchain, with the spelling of GCC/Clang or of MSVC's cl.exe."""

from __future__ import annotations

import shlex
import subprocess
import sys
from argparse import ArgumentParser, Namespace
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from shutil import which


@dataclass(frozen=True, slots=True)
class LinkOptions:
    """Libraries, library folders, and raw linker arguments, from `--link-lib`, `--link-search`, `--link-arg`."""

    libs: tuple[str, ...] = ()
    search: tuple[str, ...] = ()
    args: tuple[str, ...] = ()

    def extended(self, other: LinkOptions) -> LinkOptions:
        return LinkOptions(self.libs + other.libs, self.search + other.search, self.args + other.args)


def link_options(args: Namespace) -> LinkOptions:
    return LinkOptions(tuple(args.link_lib), tuple(args.link_search), tuple(args.link_arg))


def add_link_arguments(parser: ArgumentParser) -> None:
    """Add the repeatable link flags; the build and run commands of `sigil` share them with `sigilc`."""
    parser.add_argument("--link-lib", action="append", default=[], metavar="NAME", help="Link the library NAME")
    parser.add_argument(
        "--link-search", action="append", default=[], metavar="DIR", help="Search DIR for link libraries"
    )
    parser.add_argument(
        "--link-arg", action="append", default=[], metavar="ARG", help="Pass ARG to the linker (write --link-arg=-x)"
    )


EMIT_KINDS = ("exe", "staticlib", "shared", "header")


def add_emit_argument(parser: ArgumentParser) -> None:
    """Add the repeatable `--emit`; without it a build writes the executable only."""
    parser.add_argument(
        "--emit",
        action="append",
        choices=EMIT_KINDS,
        default=None,
        help="Output to write: exe (default), staticlib (lib<name>.a with the runtime), "
        "shared (lib<name>.so or .dylib), or header (<name>.h)",
    )


def is_msvc(compiler: str) -> bool:
    return Path(compiler).name.lower() in {"cl", "cl.exe"}


# Leave out the functions of the C runtime that nothing reaches; each has a section of its own.
_DROP_UNUSED = "-Wl,--gc-sections"


def link_command(
    compiler: str,
    inputs: Sequence[str],
    output: str,
    options: LinkOptions,
    *,
    cflags: Sequence[str] = (),
    platform: str = sys.platform,
) -> list[str]:
    """Return the command that links `inputs` (objects, or C sources the compiler builds first) into `output`."""
    if is_msvc(compiler):
        # cl.exe takes the output as /Fe and passes everything after /link to link.exe.
        libraries = [f"{name}.lib" for name in options.libs]
        folders = [f"/LIBPATH:{folder}" for folder in options.search]
        return [compiler, "/nologo", *cflags, *inputs, *libraries, f"/Fe{output}", "/link", *folders, *options.args]
    command = [compiler, *cflags, *inputs]
    command += [f"-L{folder}" for folder in options.search]
    command += [f"-l{name}" for name in options.libs]
    command += options.args
    if platform.startswith("linux"):
        command += [_DROP_UNUSED, "-no-pie", "-lm"]
    return [*command, "-o", output]


def shared_library_suffix(platform: str = sys.platform) -> str:
    return ".dylib" if platform.startswith("darwin") else ".so"


def export_list(symbols: Sequence[str], *, platform: str = sys.platform) -> str:
    """The linker file that keeps only `symbols` visible: a macOS export list, else a GNU version script."""
    if platform.startswith("darwin"):
        return "".join(f"_{symbol}\n" for symbol in symbols)
    exported = "  global:\n" + "".join(f"    {symbol};\n" for symbol in symbols) if symbols else ""
    return "{\n" + exported + "  local: *;\n};\n"


def shared_library_command(
    compiler: str,
    inputs: Sequence[str],
    output: str,
    options: LinkOptions,
    exports_file: str,
    *,
    platform: str = sys.platform,
) -> list[str]:
    """Return the command that links position-independent objects into a shared library exporting only C exports."""
    command = [compiler, "-dynamiclib" if platform.startswith("darwin") else "-shared", *inputs]
    command += [f"-L{folder}" for folder in options.search]
    command += [f"-l{name}" for name in options.libs]
    command += options.args
    if platform.startswith("darwin"):
        command.append(f"-Wl,-exported_symbols_list,{exports_file}")
    else:
        command += [_DROP_UNUSED, f"-Wl,--version-script={exports_file}", "-lm"]
    return [*command, "-o", output]


def archive_command(compiler: str, objects: Sequence[str], output: str, *, platform: str = sys.platform) -> list[str]:
    """Return the command that packs objects into a static library: lib.exe with cl.exe, libtool on macOS, else ar."""
    if is_msvc(compiler):
        return ["lib.exe", "/nologo", f"/OUT:{output}", *objects]
    if platform.startswith("darwin"):
        return ["libtool", "-static", "-o", output, *objects]
    return ["ar", "rcs", output, *objects]


_NO_OPENSSL = """\
Error: this program uses TLS or passwords, which need OpenSSL 3 with its headers, and pkg-config does not find them.
Debian, Ubuntu: sudo apt install libssl-dev pkg-config
Fedora: sudo dnf install openssl-devel pkgconf
macOS: brew install openssl@3 pkgconf"""


def openssl_flags(
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> tuple[list[str], LinkOptions]:
    """Return the compile flags and link options for OpenSSL. Without it, say what to install and end the build."""

    def query(flag: str) -> list[str]:
        command = ["pkg-config", flag, "openssl >= 3"]
        return shlex.split(run(command, capture_output=True, text=True, timeout=30, check=True).stdout)

    try:
        return query("--cflags"), LinkOptions(args=tuple(query("--libs")))
    except (OSError, subprocess.SubprocessError):
        print(_NO_OPENSSL, file=sys.stderr)
        raise SystemExit(1) from None


def libuv_flags(
    compiler: str, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> tuple[list[str], LinkOptions]:
    return _library_flags(compiler, "libuv", "uv", run)


def sqlite_flags(
    compiler: str, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> tuple[list[str], LinkOptions]:
    return _library_flags(compiler, "sqlite3", "sqlite3", run)


def _library_flags(
    compiler: str, package: str, library: str, run: Callable[..., subprocess.CompletedProcess[str]]
) -> tuple[list[str], LinkOptions]:
    """Return the compile flags and link options that pkg-config reports, or else the plain name of the library."""

    def query(flag: str) -> list[str]:
        result = run(["pkg-config", flag, package], capture_output=True, text=True, timeout=30, check=True)
        return shlex.split(result.stdout)

    if not is_msvc(compiler) and which("pkg-config") is not None:
        try:
            return query("--cflags"), LinkOptions(args=tuple(query("--libs")))
        except (OSError, subprocess.SubprocessError):
            pass  # Without its .pc file, the library may still be on the default search path.
    return [], LinkOptions(libs=(library,))
