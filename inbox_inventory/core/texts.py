"""Teksty programu po polsku i angielsku, wspólne dla okna i wiersza poleceń."""

import json
import locale
from functools import lru_cache
from pathlib import Path

LANGUAGES = ("pl", "en")
FILE = Path(__file__).with_name("texts.json")


@lru_cache(maxsize=1)
def all_texts():
    """Wczytuje słownik: klucz -> {"pl": ..., "en": ...}."""
    return json.loads(FILE.read_text(encoding="utf-8"))


def text(key, language="pl", **params):
    """Zwraca tekst w danym języku. Pola {nazwa} zamienia na wartości."""
    entry = all_texts().get(key)
    if entry is None:
        return key
    result = entry["en" if language == "en" else "pl"]
    for name, value in params.items():
        result = result.replace("{" + name + "}", str(value))
    return result


def system_language():
    """Zwraca "pl" na komputerze ustawionym po polsku, a na każdym innym "en"."""
    name = locale.getlocale()[0] or ""
    return "pl" if name.lower().startswith(("pl", "polish")) else "en"
