import ssl

from app.config import get_settings


def context() -> ssl.SSLContext:
    """For GitHub and Microsoft. Trusts the company certificate in addition to the public ones."""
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
