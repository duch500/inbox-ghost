"""Lokalna kopia bazy firm Datenanfragen (CC0-1.0). Dopasowanie tylko po domenie.

Struktura rekordów wynika z pliku schema.json tej bazy. W kopii zostają tylko
pola, których używa program:
    d domeny, n nazwa, e e-mail, f formularz, m zalecany kanał, c kraje,
    k kategorie, q jakość, s źródło
"""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from inbox_inventory.core.errors import AppError
from inbox_inventory.core.letters import is_address

BUNDLED = Path(__file__).with_name("data") / "companies.json"
SOURCE = "https://github.com/datenanfragen/data"
MAX_BYTES = 20_000_000
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}")
# Rekord dla Polski jest lepszy niż ogólny, a ogólny lepszy niż dla innego kraju.
COUNTRY_ORDER = ("pl", "all")


class CompanyBase:
    """Baza firm z wyszukiwaniem po domenie."""

    def __init__(self, data):
        self.date = data["date"]
        self.records = data["records"]
        self._by_domain = {}
        for record in self.records:
            for domain in record["d"]:
                current = self._by_domain.get(domain)
                if current is None or _rank(record) < _rank(current):
                    self._by_domain[domain] = record

    def find(self, domain):
        """Zwraca rekord o dokładnie takiej domenie albo None."""
        return self._by_domain.get(domain)

    def contact(self, record):
        """Zamienia rekord na pola kontaktu: kanał, adres, link i jakość."""
        medium, email, form = record["m"], record["e"], record["f"]
        source, quality = record["s"], record["q"]
        if form and (medium == "webform" or not email):
            return {"channel": "form", "url": form, "quality": quality}
        if medium in ("letter", "fax") or not email:
            return {"channel": "letter", "url": source, "quality": quality}
        return {"channel": "email", "email": email, "url": source, "quality": quality}


def _rank(record):
    """Im mniejsza wartość, tym lepszy rekord."""
    places = [COUNTRY_ORDER.index(c) for c in record["c"] if c in COUNTRY_ORDER]
    return (min(places, default=len(COUNTRY_ORDER)), record["q"] == "scraped", record["n"])


def load(paths=None):
    """Wczytuje nowszą z kopii: dołączoną do programu albo pobraną."""
    bundled = _read(BUNDLED)
    if paths and paths.companies.exists():
        try:
            downloaded = _read(paths.companies)
            if downloaded.date >= bundled.date:
                return downloaded
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # Uszkodzona kopia nie blokuje programu.
    return bundled


def _read(path):
    """Czyta plik z bazą."""
    return CompanyBase(json.loads(path.read_text(encoding="utf-8")))


def convert(raw_records, date):
    """Zamienia oryginalne rekordy na zapis programu. Wadliwe pomija."""
    records = []
    for raw in raw_records:
        record = _convert_one(raw)
        if record:
            records.append(record)
    if len(records) < 1000:
        # Prawdziwa baza ma ok. 3000 firm. Tak mała oznacza zmianę formatu.
        raise AppError("error.base_format")
    records.sort(key=lambda record: (record["d"], record["n"]))
    return {"source": SOURCE, "license": "CC0-1.0", "date": date, "records": records}


def _convert_one(raw):
    """Wybiera potrzebne pola i sprawdza ich typy."""
    if not isinstance(raw, dict):
        return None
    domains = _domains(raw)
    if not domains:
        return None
    email = _text(raw, "email")
    sources = [item for item in _list(raw, "sources") if _is_link(item)]
    form = _text(raw, "webform")
    return {
        "d": domains,
        "n": _text(raw, "name"),
        "e": email if is_address(email) else "",
        "f": form if _is_link(form) else "",
        "m": _text(raw, "suggested-transport-medium"),
        "c": _list(raw, "relevant-countries"),
        "k": _list(raw, "categories"),
        "q": _text(raw, "quality"),
        "s": sources[0] if sources else "",
    }


def _domains(raw):
    """Domena strony firmy i te pozycje z "runs", które same są domenami."""
    found = []
    parts = urlsplit(_text(raw, "web"))
    path = parts.path.strip("/")
    # Dłuższa ścieżka to zwykle profil w cudzym serwisie, a nie strona firmy.
    if parts.hostname and len(path) <= 5:
        found.append(parts.hostname)
    found += _list(raw, "runs")
    names = [item.strip().lower().removeprefix("www.") for item in found]
    return sorted({name for name in names if DOMAIN.fullmatch(name)})


def _text(raw, key):
    """Zwraca pole tekstowe albo pusty tekst."""
    value = raw.get(key, "")
    return value.strip() if isinstance(value, str) else ""


def _list(raw, key):
    """Zwraca listę tekstów albo pustą listę."""
    value = raw.get(key, [])
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _is_link(text):
    """Dopuszcza tylko zwykłe adresy stron."""
    try:
        parts = urlsplit(text)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def write(path, data):
    """Zapisuje bazę po jednej firmie w wierszu, żeby zmiany było widać w gicie."""
    rows = [json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in data["records"]]
    head = {key: data[key] for key in ("source", "license", "date")}
    text = json.dumps(head, ensure_ascii=False)[:-1] + ', "records": [\n' + ",\n".join(rows) + "\n]}\n"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    temporary.replace(path)
