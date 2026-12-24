"""Strumieniowe czytanie nagłówków z pliku MBOX (Google Takeout).

Plik może mieć wiele GB, dlatego czytamy go kawałkami i oddajemy wiadomości
po jednej. Treść trzeba przejrzeć, żeby znaleźć początek następnej wiadomości,
ale każdy jej kawałek jest od razu porzucany.

Ograniczenie: zakładamy, że Takeout poprzedza znakiem ">" linie treści
zaczynające się od "From ". Google tego chyba nie dokumentuje. Jeżeli tak nie
jest, nadawca może w treści podrobić linię pasującą do SEPARATOR i w ten sposób
dodać fałszywą wiadomość.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.errors import HeaderParseError
from email.header import decode_header
from email.utils import parseaddr, parsedate_to_datetime, unquote

CHUNK_SIZE = 64 * 1024
MAX_HEADER_BYTES = 1024 * 1024
# Dekoder z biblioteki zwalnia kwadratowo: złośliwy 1 MB zajmował mu kilkanaście
# sekund. Dłuższych tekstów nie dekodujemy, tylko liczymy je jako błąd.
MAX_DECODE_CHARS = 64 * 1024

KEPT_HEADERS = {
    b"from",
    b"to",
    b"subject",
    b"date",
    b"list-unsubscribe",
    b"authentication-results",
    b"x-gmail-labels",
}

# Przykład: From 123@xxx Mon Jan 06 04:49:45 +0000 2020
# Strefa czasowa jest opcjonalna. Grupa 1 to sama data.
SEPARATOR = re.compile(
    rb"From \S+ +"
    rb"((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) +"
    rb"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) +"
    rb"\d{1,2} +\d{2}:\d{2}:\d{2} +(?:[+-]\d{4} +)?\d{4})\s*"
)


@dataclass
class ReadStats:
    """Liczniki skanu. Pokazują, ilu danych nie udało się odczytać."""

    messages: int = 0
    decode_errors: int = 0
    date_errors: int = 0
    fallback_dates: int = 0
    missing_senders: int = 0
    rejected_separators: int = 0
    truncated_headers: int = 0


@dataclass(frozen=True)
class MessageHeaders:
    """Odczytane nagłówki jednej wiadomości. To nadal dane niezaufane."""

    sender_name: str
    sender_address: str
    to: str
    subject: str
    date: datetime | None
    list_unsubscribe: bool
    auth_results: tuple[str, ...]
    labels: tuple[str, ...]


@dataclass
class _RawMessage:
    """Surowe bajty nagłówków zbierane w trakcie czytania."""

    separator_date: str
    headers: list[tuple[bytes, bytearray]] = field(default_factory=list)
    size: int = 0
    keep_current: bool = False
    truncated: bool = False

    def add(self, chunk, starts_line):
        """Dodaje kawałek nagłówka, pilnując limitu rozmiaru."""
        self.size += len(chunk)
        if self.size > MAX_HEADER_BYTES:
            self.truncated = True
            return
        if starts_line and not chunk.startswith((b" ", b"\t")):
            self._start_header(chunk)
        elif self.keep_current:
            self.headers[-1][1].extend(chunk)

    def _start_header(self, chunk):
        """Zaczyna nowy nagłówek; niepotrzebne nazwy pomija."""
        name, colon, value = chunk.partition(b":")
        name = name.strip().lower()
        self.keep_current = bool(colon) and name in KEPT_HEADERS
        if self.keep_current:
            self.headers.append((name, bytearray(value)))

    def values(self, name):
        """Zwraca wszystkie wartości nagłówka w kolejności z pliku."""
        return [bytes(value) for key, value in self.headers if key == name]

    def first(self, name):
        """Zwraca pierwszą wartość nagłówka albo puste bajty."""
        values = self.values(name)
        return values[0] if values else b""


def read_headers(path, stats):
    """Otwiera plik tylko do odczytu i oddaje kolejne MessageHeaders."""
    with open(path, "rb") as stream:
        yield from read_stream(stream, stats)


def read_stream(stream, stats):
    """Jak read_headers, ale dla otwartego strumienia bajtów."""
    for raw in _iter_raw_messages(stream, stats):
        stats.messages += 1
        stats.truncated_headers += raw.truncated
        yield _build_message(raw, stats)


def _iter_chunks(stream):
    """Oddaje pary (czy to początek linii, kawałek do CHUNK_SIZE bajtów)."""
    starts_line = True
    while chunk := stream.readline(CHUNK_SIZE):
        yield starts_line, chunk
        starts_line = chunk.endswith(b"\n")


def _iter_raw_messages(stream, stats):
    """Dzieli strumień na wiadomości. Treść pomija."""
    message = None
    in_headers = False
    for starts_line, chunk in _iter_chunks(stream):
        separator_date = _match_separator(starts_line, chunk, stats)
        if separator_date:
            if message:
                yield message
            message = _RawMessage(separator_date)
            in_headers = True
        elif in_headers and starts_line and chunk in (b"\n", b"\r\n"):
            in_headers = False
        elif in_headers:
            message.add(chunk, starts_line)
    if message:
        yield message


def _match_separator(starts_line, chunk, stats):
    """Zwraca datę z linii rozdzielającej wiadomości albo None."""
    if not starts_line or not chunk.startswith(b"From "):
        return None
    match = SEPARATOR.fullmatch(chunk)
    if match:
        return match.group(1).decode("ascii")
    stats.rejected_separators += 1
    return None


def _build_message(raw, stats):
    """Zamienia surowe nagłówki na MessageHeaders."""
    name, address = _parse_sender(raw.first(b"from"), stats)
    auth_results = raw.values(b"authentication-results")
    return MessageHeaders(
        sender_name=name,
        sender_address=address,
        to=_decode_value(raw.first(b"to"), stats),
        subject=_decode_value(raw.first(b"subject"), stats),
        date=_parse_date(raw, stats),
        list_unsubscribe=bool(raw.first(b"list-unsubscribe").strip()),
        auth_results=tuple(_decode_value(value, stats) for value in auth_results),
        labels=_parse_labels(raw.first(b"x-gmail-labels"), stats),
    )


def _bytes_to_text(value, stats):
    """Zamienia bajty na tekst UTF-8 i usuwa złamania linii."""
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError:
        stats.decode_errors += 1
        text = value.decode("utf-8", errors="replace")
    return text.replace("\r", "").replace("\n", "")


def _decode_words(text, stats):
    """Dekoduje fragmenty RFC 2047. Przy błędzie zostawia tekst bez zmian."""
    if "=?" not in text:
        return _clean(text)
    if len(text) > MAX_DECODE_CHARS:
        stats.decode_errors += 1
        return _clean(text)
    try:
        parts = [_decode_part(*part) for part in decode_header(text)]
        text = "".join(parts)
    except (HeaderParseError, LookupError, ValueError):
        stats.decode_errors += 1
    return _clean(text)


def _decode_part(part, charset):
    """Dekoduje jeden fragment zwrócony przez decode_header."""
    if isinstance(part, str):
        return part
    # decode_header zapisuje niezakodowane fragmenty w raw-unicode-escape.
    return part.decode(charset or "raw-unicode-escape")


def _clean(text):
    """Zamienia znaki sterujące na spacje i skleja wielokrotne spacje.

    Cc to znaki sterujące, Cs to połówki par UTF-16, których nie da się
    później zapisać do pliku.
    """
    chars = [" " if unicodedata.category(c) in ("Cc", "Cs") else c for c in text]
    return " ".join("".join(chars).split())


def _decode_value(value, stats):
    """Pełna droga od surowych bajtów nagłówka do czystego tekstu."""
    return _decode_words(_bytes_to_text(value, stats), stats)


def _parse_sender(value, stats):
    """Zwraca (nazwa, adres). Adres wydziela PRZED dekodowaniem nazwy.

    Inaczej zakodowana nazwa mogłaby po zdekodowaniu udawać adres.
    """
    text = _bytes_to_text(value, stats).strip()
    name, address = _split_last_brackets(text)
    if not address:
        name, address = _parse_with_library(text)
    address = _clean(address).lower()
    if not address:
        stats.missing_senders += 1
    return _decode_words(name, stats), address


def _split_last_brackets(text):
    """Czyta typową postać: nazwa <adres>. Inaczej zwraca puste teksty.

    Robimy to sami, bo parseaddr w starszych wersjach Pythona dla
    "bank@example.pl <x@example.org>" zwraca adres udawany, a nie prawdziwy.
    """
    start = text.rfind("<")
    if start == -1 or not text.endswith(">") or "@" not in text[start:]:
        return "", ""
    return unquote(text[:start].strip()), text[start + 1 : -1]


def _parse_with_library(text):
    """Czyta pozostałe postacie, np. sam adres albo adres z komentarzem."""
    try:
        name, address = parseaddr(text)
    except RecursionError:
        # Tysiące zagnieżdżonych nawiasów przepełniają parser z biblioteki.
        return "", ""
    return (name, address) if "@" in address else (text, "")


def _parse_date(raw, stats):
    """Zwraca datę z Date, a gdy się nie da, z linii rozdzielającej."""
    date = _to_utc(raw.first(b"date").decode("ascii", errors="replace"))
    if date:
        return date
    stats.date_errors += 1
    date = _to_utc(raw.separator_date)
    if date:
        stats.fallback_dates += 1
    return date


def _to_utc(text):
    """Zamienia tekst na datę UTC albo None. Brak strefy traktuje jako UTC."""
    try:
        date = parsedate_to_datetime(text)
        if date.tzinfo is None:
            return date.replace(tzinfo=timezone.utc)
        return date.astimezone(timezone.utc)
    except (ValueError, TypeError, IndexError, OverflowError):
        return None


def _parse_labels(value, stats):
    """Najpierw dekoduje całą listę, potem dzieli: przecinki bywają zakodowane."""
    labels = _decode_value(value, stats).split(",")
    return tuple(label.strip() for label in labels if label.strip())
