"""Optional photo URL extraction. No image downloads on the runner."""
from urllib.parse import urljoin, urlsplit


def first_photo(candidates, base=''):
    for value in candidates:
        if not isinstance(value, str) or not value.strip():
            continue
        value = value.strip()
        if value.lower().startswith(('data:', 'javascript:', 'blob:')):
            continue
        try:
            url = urljoin(base, value)
            parsed = urlsplit(url)
            if parsed.scheme == 'https' and parsed.hostname and not parsed.username:
                return url
        except ValueError:
            continue
    return None


def card_photo(card, base):
    for image in card.select('img'):
        url = first_photo((image.get('data-src'), image.get('data-lazy-src'), image.get('src')), base)
        if url:
            return url
    return None
