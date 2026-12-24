"""Dane logowania w systemowym magazynie haseł (Windows i macOS).

Nigdy nie trafiają do pliku. Zapisujemy tylko to, co potrzebne do odnowienia
dostępu: identyfikator klienta, jego sekret i token odświeżania.
"""

import json

from inbox_inventory.core.errors import AppError

SERVICE, ACCOUNT = "inbox-ghost", "gmail"
# Windows przyjmuje 2560 bajtów, a keyring zapisuje 2 bajty na znak: 1280 znaków.
MAX_LENGTH = 1280


def _keyring():
    """Zwraca bibliotekę keyring z bezpiecznym magazynem albo zgłasza błąd."""
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        raise AppError("error.keyring_missing") from None
    backend = keyring.get_keyring()
    # Dodatki potrafią zapisywać hasła zwykłym tekstem w pliku. Tego nie chcemy.
    if isinstance(backend, fail.Keyring) or "plaintext" in type(backend).__name__.lower():
        raise AppError("error.keyring_missing")
    return keyring


def save(values):
    """Zapisuje dane logowania."""
    text = json.dumps(values, separators=(",", ":"))
    if len(text.encode("utf-16-le")) > 2 * MAX_LENGTH:
        raise AppError("error.token_too_long")
    _guard(lambda ring: ring.set_password(SERVICE, ACCOUNT, text))


def load():
    """Zwraca dane logowania albo None."""
    text = _guard(lambda ring: ring.get_password(SERVICE, ACCOUNT))
    if not text:
        return None
    try:
        values = json.loads(text)
        return values if all(values.get(k) for k in ("client_id", "refresh_token")) else None
    except (ValueError, AttributeError):
        return None


def delete():
    """Usuwa dane logowania, jeśli są."""
    if load_raw():
        _guard(lambda ring: ring.delete_password(SERVICE, ACCOUNT))


def load_raw():
    """Sprawdza, czy wpis istnieje, także uszkodzony."""
    return _guard(lambda ring: ring.get_password(SERVICE, ACCOUNT))


def _guard(action):
    """Zamienia błędy magazynu na komunikat bez szczegółów wpisu."""
    ring = _keyring()
    try:
        return action(ring)
    except Exception as error:
        raise AppError("error.keyring_failed", reason=type(error).__name__) from None
