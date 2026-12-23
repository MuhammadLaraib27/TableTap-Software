from app.core.config import settings


def media_url(value: str | None) -> str | None:
    """Images are stored as '/media/<file>' and expanded with API_BASE_URL on output, so
    changing the domain does not break every stored image. Old rows holding a full URL
    are returned unchanged."""
    if value and value.startswith("/"):
        return f"{settings.API_BASE_URL.rstrip('/')}{value}"
    return value
