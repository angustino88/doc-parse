import ssl
from pathlib import Path

from app.config import get_settings


def context() -> ssl.SSLContext:
    """For GitHub, Bitbucket and Microsoft. Trusts the company certificate and the public ones."""
    context = ssl.create_default_context()
    path = get_settings().ca_file
    data = path.read_bytes() if path and path.is_file() else b""
    if data:
        # Windows exports certificates as text (PEM) or binary (DER)
        pem = b"-----BEGIN" in data
        context.load_verify_locations(cadata=data.decode("ascii", "ignore") if pem else data)
        # Many company certificates miss details that only the strict mode asks for
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return context


def bundle(target: Path) -> Path | None:
    """The same for git, which needs all of them in one file. None: git finds the public ones."""
    public = Path(ssl.get_default_verify_paths().cafile or "/etc/ssl/certs/ca-certificates.crt")
    if not public.is_file():
        return None
    path = get_settings().ca_file
    data = path.read_bytes() if path and path.is_file() else b""
    if data and b"-----BEGIN" not in data:
        data = ssl.DER_cert_to_PEM_cert(data).encode()
    target.write_bytes(public.read_bytes() + b"\n" + data)
    return target
