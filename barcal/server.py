import os
from urllib.parse import urlsplit


def public_url() -> str | None:
    value = os.getenv("BARCAL_PUBLIC_URL", "").strip()
    if not value:
        return None

    url = urlsplit(value)
    if (
        url.scheme != "https" or not url.hostname or url.username is not None
        or url.port == 0 or url.path not in ("", "/")
        or any(char.isspace() or char in "\\?#" for char in value)
    ):
        raise ValueError("BARCAL_PUBLIC_URL must be an HTTPS origin")
    return value.rstrip("/")
