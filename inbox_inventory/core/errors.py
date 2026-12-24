"""Błędy z kodem zamiast gotowego zdania. Zdanie w wybranym języku daje texts.py."""


class AppError(Exception):
    """Błąd, który można pokazać użytkownikowi.

    W params nie wolno umieszczać tokenu, nazwiska ani adresu użytkownika.
    """

    def __init__(self, code, **params):
        super().__init__(code)
        self.code = code
        self.params = params


class GmailRefused(AppError):
    """Gmail odmówił (401, 403, 429) albo logowanie wygasło. Nic się nie wydarzyło."""


class DraftMissing(AppError):
    """Szkicu nie ma już w Gmailu (404)."""
