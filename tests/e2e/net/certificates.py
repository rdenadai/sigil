"""Certificates for the tests of TLS. Each run makes its own with the `openssl` command, and none is in the repository."""

from __future__ import annotations

import shutil
import ssl
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import HANG_SECONDS

_CONFIG = """
[ca]
default_ca = own
[own]
database = index.txt
new_certs_dir = .
rand_serial = yes
default_md = sha256
policy = any
unique_subject = no
[any]
commonName = supplied
[server]
subjectAltName = {names}
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
"""
# A date of `openssl ca`, far enough from the clock of any machine.
PAST, FUTURE = "20200102000000Z", "20900304000000Z"


def require_openssl() -> None:
    if shutil.which("openssl") is None:
        pytest.skip("the openssl command is not available")
    found = subprocess.run(["pkg-config", "--exists", "openssl >= 3"], check=False)
    if found.returncode != 0:
        pytest.skip("OpenSSL 3 is not available through pkg-config")


class Authority:
    """A certificate authority in a folder: `trust` is its certificate."""

    def __init__(self, folder: Path) -> None:
        require_openssl()
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.trust = folder / "ca.pem"
        (folder / "index.txt").touch()
        self._openssl(
            *("req", "-x509", *self._new_key("ca"), "-out", "ca.pem", "-subj", "/CN=Test authority", "-days", "30"),
            *("-addext", "keyUsage=critical,keyCertSign,cRLSign"),
        )

    def _openssl(self, *arguments: str) -> None:
        subprocess.run(["openssl", *arguments], cwd=self.folder, check=True, capture_output=True, timeout=HANG_SECONDS)

    @staticmethod
    def _new_key(name: str) -> tuple[str, ...]:
        return "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", f"{name}.key"

    def issue(self, name: str, names: str, *, start: str = PAST, end: str = FUTURE) -> tuple[Path, Path]:
        """Make a certificate for `names`, such as `DNS:localhost,IP:127.0.0.1`. Returns its file and that of its key."""
        (self.folder / f"{name}.cnf").write_text(_CONFIG.format(names=names))
        self._openssl("req", "-new", *self._new_key(name), "-out", f"{name}.csr", "-subj", f"/CN={name}")
        self._openssl(
            *(
                "ca",
                "-batch",
                "-config",
                f"{name}.cnf",
                "-extensions",
                "server",
                "-cert",
                "ca.pem",
                "-keyfile",
                "ca.key",
            ),
            *("-startdate", start, "-enddate", end, "-in", f"{name}.csr", "-out", f"{name}.pem", "-notext"),
        )
        return self.folder / f"{name}.pem", self.folder / f"{name}.key"


def server_context(files: tuple[Path, Path]) -> ssl.SSLContext:
    """The other side of a client in Sigil."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(*files)
    return context
