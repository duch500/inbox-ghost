"""Firmy, których nie wolno ruszać, i firmy wymagające ostrożności.

"Zostaw" i lista "nie ruszaj" to twarda blokada użytkownika: pismo nie powstanie.
"Ostrożnie" ustala program: jest ostrzeżenie, osobne potwierdzenie i brak
zatwierdzania grupowego.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).with_name("protection.json")


@lru_cache(maxsize=1)
def _lists():
    """Wczytuje listy ogólne."""
    return json.loads(FILE.read_text(encoding="utf-8"))


def ascii_domain(domain):
    """Zamienia polskie znaki w domenie na zapis xn--, jak w adresach e-mail."""
    if domain.isascii():
        return domain
    try:
        return domain.encode("idna").decode("ascii")
    except UnicodeError:
        return domain


def same_or_sub(domain, pattern):
    """Ta sama domena albo jej subdomena, nigdy fragment tekstu."""
    domain = ascii_domain((domain or "").strip().lower().rstrip("."))
    pattern = ascii_domain(pattern or "")
    return bool(pattern) and (domain == pattern or domain.endswith("." + pattern))


def address_domain(email):
    """Zwraca domenę adresu albo pusty tekst."""
    return email.rpartition("@")[2].strip().lower() if "@" in (email or "") else ""


def blocked_by(protected, *domains):
    """Zwraca chronioną domenę, która pasuje do którejś z podanych, albo None."""
    for domain in domains:
        for pattern in protected:
            if same_or_sub(domain, pattern):
                return pattern
    return None


def load_protected(db):
    """Zbiera domeny, do których nie wolno pisać: decyzja "zostaw" i lista użytkownika."""
    rows = db.execute(
        "SELECT domain FROM protected UNION SELECT domain FROM companies WHERE decision = 'keep'"
    )
    return {row[0] for row in rows}


def risk(domain, name="", evidence=(), categories=(), my_address=""):
    """Zwraca powód ostrożności: main_mail, bank, insurer, office, money albo ''."""
    lists = _lists()
    if _is_main_mail(domain, my_address, lists["mail_providers"]):
        return "main_mail"
    words = set(re.findall(r"\w+", (name or "").lower()))
    for kind in ("bank", "insurer", "office", "money"):
        if (
            any(same_or_sub(domain, item) for item in lists["domains"].get(kind, ()))
            or any(same_or_sub(domain, item) for item in lists["suffixes"].get(kind, ()))
            or any(part in domain for part in lists["words"][kind])
            or words.intersection(lists["names"][kind])
            or any(lists["categories"].get(item) == kind for item in categories)
        ):
            return kind
    # Faktura lub płatność: mogą tam być zakupy, bilety albo saldo.
    return "money" if "payment" in evidence else ""


def _is_main_mail(domain, my_address, providers):
    """Sprawdza, czy to dostawca skrzynki, z której korzysta użytkownik."""
    mine = address_domain(my_address)
    if mine and same_or_sub(domain, mine):
        return True
    return any(
        mine in group and any(same_or_sub(domain, item) for item in group) for group in providers
    )
