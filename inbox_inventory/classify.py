"""Przypisywanie sygnałów wiadomościom na podstawie rules.json.

Oceniamy tylko temat i obecność List-Unsubscribe. Sygnał to poszlaka, a nie
dowód: temat może napisać każdy, także oszust.
"""

import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path

DEFAULT_RULES = Path(__file__).with_name("rules.json")

CLOSURE = "closure"
PAYMENT = "payment"
NEWSLETTER = "newsletter"
MAIL = "mail"
STRONG_SIGNALS = frozenset(
    {"login_code", "password_reset", "login_alert", "registration", PAYMENT}
)
PHRASE_SIGNALS = STRONG_SIGNALS | {CLOSURE}
ALL_SIGNALS = PHRASE_SIGNALS | {NEWSLETTER, MAIL}


class RulesError(ValueError):
    """Plik z regułami ma błędną treść."""


@dataclass(frozen=True)
class Rules:
    """Reguły gotowe do użycia: frazy są już znormalizowane."""

    weights: dict[str, int]
    reply_prefixes: tuple[str, ...]
    phrases: dict[str, tuple[str, ...]]
    exclude: dict[str, tuple[str, ...]]
    spam_labels: frozenset[str]
    two_part_suffixes: frozenset[str]
    free_mail_domains: frozenset[str]


def normalize(text):
    """Sprowadza tekst do małych liter bez polskich znaków i interpunkcji.

    Wynik ma pojedyncze spacje między słowami i po jednej na brzegach.
    Dzięki temu szukanie " fraza " samo pilnuje granic słów.
    """
    text = unicodedata.normalize("NFKD", text.casefold()).replace("ł", "l")
    chars = []
    for char in text:
        if char.isalnum():
            chars.append(char)
        elif unicodedata.category(char) not in ("Mn", "Cf"):
            chars.append(" ")
        # Mn (ogonki, kreski) i Cf (znaki niewidoczne) znikają bez śladu.
    words = " ".join("".join(chars).split())
    # "e-mail" i "email" mają znaczyć to samo.
    return f" {words} ".replace(" e mail ", " email ")


def load_rules(path=DEFAULT_RULES):
    """Wczytuje i sprawdza rules.json. Błędna treść daje RulesError."""
    try:
        # utf-8-sig, bo Notatnik potrafi dopisać BOM na początku pliku.
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return _build_rules(data)
    except (KeyError, TypeError, AttributeError) as error:
        raise RulesError(f"zła struktura pliku: {error!r}") from error
    except ValueError as error:
        raise RulesError(str(error)) from error


def _build_rules(data):
    """Buduje Rules z wczytanego JSON."""
    _check_names(data["weights"], ALL_SIGNALS, "weights")
    _check_names(data["phrases"], PHRASE_SIGNALS, "phrases")
    _check_names(data["exclude"], PHRASE_SIGNALS, "exclude")
    phrases = {}
    for name, languages in data["phrases"].items():
        phrases[name] = _normalize_all(languages["pl"]) + _normalize_all(languages["en"])
    return Rules(
        weights={name: int(value) for name, value in data["weights"].items()},
        reply_prefixes=tuple(f"{p.casefold()}:" for p in data["reply_prefixes"]),
        phrases=phrases,
        exclude={name: _normalize_all(items) for name, items in data["exclude"].items()},
        spam_labels=_lowercase_set(data["spam_labels"]),
        two_part_suffixes=_lowercase_set(data["two_part_suffixes"]),
        free_mail_domains=_lowercase_set(data["free_mail_domains"]),
    )


def _check_names(section, expected, label):
    """Wykrywa literówki i brakujące sygnały."""
    wrong = set(section) ^ expected
    if wrong:
        raise RulesError(f"sekcja {label}, brakujące lub nieznane: {sorted(wrong)}")


def _lowercase_set(items):
    """Zamienia listę etykiet lub domen na zbiór pisany małymi literami."""
    if not isinstance(items, list):
        raise RulesError(f"oczekiwano listy, jest: {items!r}")
    return frozenset(item.strip().casefold() for item in items)


def _normalize_all(items):
    """Normalizuje listę fraz. Pusta fraza to błąd."""
    if not isinstance(items, list):
        raise RulesError(f"oczekiwano listy fraz, jest: {items!r}")
    normalized = tuple(normalize(item) for item in items)
    if any(not phrase.strip() for phrase in normalized):
        raise RulesError("pusta fraza")
    return normalized


def classify(message, rules):
    """Zwraca sygnały wiadomości, od największej wagi. Zawsze co najmniej jeden."""
    found = _match_subject(message.subject, rules)
    if message.list_unsubscribe:
        found.append(NEWSLETTER)
    if not found:
        found.append(MAIL)
    return tuple(sorted(found, key=lambda name: (-rules.weights[name], name)))


def _match_subject(subject, rules):
    """Szuka w temacie sygnałów opisanych frazami."""
    if _is_reply(subject, rules):
        return []
    text = normalize(subject)
    found = [name for name in rules.phrases if _matches(text, name, rules)]
    # Zamknięcie wyklucza inne sygnały z tej samej wiadomości. Inaczej sygnał
    # mocny miałby tę samą datę i zamknięcie nigdy nie byłoby od niego nowsze.
    return [CLOSURE] if CLOSURE in found else found


def _matches(text, name, rules):
    """Sprawdza, czy jest fraza sygnału i nie ma frazy wykluczającej."""
    if any(phrase in text for phrase in rules.exclude[name]):
        return False
    return any(phrase in text for phrase in rules.phrases[name])


def _is_reply(subject, rules):
    """Odpowiedzi i przekazania (Re:, Odp:) piszą zwykle ludzie, nie serwisy."""
    return subject.casefold().lstrip().startswith(rules.reply_prefixes)


def is_own_message(message, my_addresses):
    """Sprawdza, czy wiadomość wysłał właściciel skrzynki."""
    own = {address.strip().lower() for address in my_addresses}
    return message.sender_address in own
