"""Grupowanie wiadomości po domenie nadawcy i ustalanie statusu.

Dla każdej domeny trzymamy tylko podsumowanie, a nie listę wiadomości.
Wiadomości niewiarygodne (Spam lub nieudane uwierzytelnienie) wpływają na
liczbę maili, daty śladów i ostrzeżenia, ale nie są dowodem konta.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from inbox_inventory.classify import CLOSURE, PAYMENT, STRONG_SIGNALS

DELETED = "prawdopodobnie usunięte"
ACTIVE = "prawdopodobnie aktywne"
UNCERTAIN = "niepewne"
MARKETING = "tylko marketing lub korespondencja"
STATUS_ORDER = (ACTIVE, UNCERTAIN, MARKETING, DELETED)

ACTIVE_PERIOD = timedelta(days=730)
SUBSCRIPTION_PERIOD = timedelta(days=400)
# Faktura i potwierdzenie płatności przychodzą często osobno, w odstępie dni.
SAME_PAYMENT_DAYS = 5

# Z domen darmowej poczty płatności pomijamy: fakturę może wysłać osoba prywatna.
FREE_MAIL_SIGNALS = (STRONG_SIGNALS - {PAYMENT}) | {CLOSURE}

GOOGLE_SERVER = "mx.google.com"
AUTH_RESULT = re.compile(r"\s*(spf|dkim|dmarc)\s*=\s*(\w+)", re.IGNORECASE)

CODE_PATTERNS = (
    # Cyfry w grupach: 123 456, 123-456, 12 34 56.
    re.compile(r"(?<!\d)(?:\d{3,4}(?:[ -]\d{3,4})+|\d{2}(?:[ -]\d{2}){2,})(?!\d)"),
    # Co najmniej 5 znaków, w tym litera i cyfra: RF5K2.
    re.compile(r"\b(?=\w*\d)(?=\w*[^\W\d_])\w{5,}\b"),
    # Co najmniej 4 cyfry z rzędu.
    re.compile(r"\d{4,}"),
)


@dataclass(frozen=True)
class Subscription:
    """Płatności z ostatnich 400 dni."""

    payments: int
    last: datetime
    cycle: str


@dataclass(frozen=True)
class Account:
    """Jeden wiersz wyniku. Teksty z maili to nadal dane niezaufane."""

    domain: str
    sender_name: str
    status: str
    evidence: tuple[str, ...]
    first_seen: datetime | None
    last_seen: datetime | None
    messages: int
    subscription: Subscription | None
    warnings: tuple[str, ...]
    sample_subject: str


@dataclass
class _Group:
    """Podsumowanie jednej domeny, uzupełniane wiadomość po wiadomości."""

    messages: int = 0
    spam: int = 0
    suspicious: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    names: Counter = field(default_factory=Counter)
    untrusted_names: Counter = field(default_factory=Counter)
    evidence: set[str] = field(default_factory=set)
    last_strong: datetime | None = None
    last_closure: datetime | None = None
    payment_dates: list[datetime] = field(default_factory=list)
    best_rank: tuple | None = None
    best_subject: str = ""


class Inventory:
    """Zbiera wiadomości i na końcu oddaje listę kont."""

    def __init__(self, rules, now):
        self.rules = rules
        self.now = now
        self.skipped_free_mail = 0
        self._groups = {}

    def add(self, message, signals):
        """Dolicza wiadomość do grupy jej domeny."""
        domain = registered_domain(message.sender_address, self.rules.two_part_suffixes)
        if not domain:
            return
        spam = is_spam(message.labels, self.rules.spam_labels)
        suspicious = is_suspicious(message.auth_results)
        trusted = not (spam or suspicious)
        if domain in self.rules.free_mail_domains:
            if not trusted or not FREE_MAIL_SIGNALS.intersection(signals):
                self.skipped_free_mail += 1
                return
        group = self._groups.setdefault(domain, _Group())
        date = self._usable_date(message.date)
        group.messages += 1
        group.spam += spam
        group.suspicious += suspicious
        group.first_seen = _earlier(group.first_seen, date)
        group.last_seen = _later(group.last_seen, date)
        if trusted:
            self._add_evidence(group, message, signals, date)
        elif message.sender_name:
            group.untrusted_names[message.sender_name] += 1

    def _usable_date(self, date):
        """Odrzuca daty z przyszłości: inaczej konto byłoby zawsze aktywne."""
        if date is None or date > self.now + timedelta(days=1):
            return None
        return date

    def _add_evidence(self, group, message, signals, date):
        """Zapisuje dowody z wiarygodnej wiadomości."""
        if message.sender_name:
            group.names[message.sender_name] += 1
        group.evidence.update(signals)
        if STRONG_SIGNALS.intersection(signals):
            group.last_strong = _later(group.last_strong, date)
        if CLOSURE in signals:
            group.last_closure = _later(group.last_closure, date)
        if PAYMENT in signals and date:
            group.payment_dates.append(date)
        # Sygnały są posortowane, więc pierwszy ma największą wagę.
        weight = self.rules.weights[signals[0]]
        rank = (weight, date or datetime.min.replace(tzinfo=timezone.utc))
        if group.best_rank is None or rank > group.best_rank:
            group.best_rank = rank
            group.best_subject = mask_codes(message.subject)

    def accounts(self):
        """Zwraca konta uporządkowane według statusu, potem domeny."""
        rows = [self._account(domain, group) for domain, group in self._groups.items()]
        return sorted(rows, key=lambda row: (STATUS_ORDER.index(row.status), row.domain))

    def _account(self, domain, group):
        """Zamienia podsumowanie domeny na wiersz wyniku."""
        weights = self.rules.weights
        return Account(
            domain=mark_invisible(domain),
            sender_name=_most_common(group.names or group.untrusted_names),
            status=find_status(group, self.now),
            evidence=tuple(sorted(group.evidence, key=lambda s: (-weights[s], s))),
            first_seen=group.first_seen,
            last_seen=group.last_seen,
            messages=group.messages,
            subscription=find_subscription(group.payment_dates, self.now),
            warnings=_warnings(domain, group),
            sample_subject=group.best_subject,
        )


def registered_domain(address, two_part_suffixes):
    """Sprowadza adres do domeny rejestrowanej: a@x.firma.com.pl -> firma.com.pl."""
    domain = address.rpartition("@")[2].strip(".")
    labels = domain.split(".")
    size = 3 if ".".join(labels[-2:]) in two_part_suffixes else 2
    return ".".join(labels[-size:])


def is_spam(labels, spam_labels):
    """Sprawdza, czy wiadomość ma etykietę Spam."""
    return any(label.casefold() in spam_labels for label in labels)


def is_suspicious(auth_results):
    """Sprawdza uwierzytelnienie nadawcy w nagłówku dodanym przez Gmail.

    Podejrzane: DMARC nieudany; albo brak rozstrzygnięcia DMARC, przy czym
    SPF lub DKIM jest nieudany i żaden z nich nie jest udany.
    Brak danych nie jest podejrzany.
    """
    results = _google_results(auth_results)
    dmarc = {value for method, value in results if method == "dmarc"}
    others = {value for method, value in results if method != "dmarc"}
    if "fail" in dmarc:
        return True
    if "pass" in dmarc or "pass" in others:
        return False
    return bool(others & {"fail", "softfail"})


def _google_results(auth_results):
    """Zwraca pary (metoda, wynik) z pierwszego nagłówka mx.google.com.

    Bierzemy pierwszy od góry, bo serwer odbiorcy dopisuje swój nagłówek nad
    tymi, które mógł wstawić nadawca.
    """
    for header in auth_results:
        server, *parts = header.split(";")
        if server.strip().lower() == GOOGLE_SERVER:
            matches = [AUTH_RESULT.match(part) for part in parts]
            return [(m[1].lower(), m[2].lower()) for m in matches if m]
    return []


def find_status(group, now):
    """Ustala status. Kolejność warunków pochodzi ze specyfikacji."""
    has_strong = bool(STRONG_SIGNALS & group.evidence)
    if CLOSURE in group.evidence and not has_strong:
        return DELETED
    if group.last_closure and group.last_strong and group.last_closure > group.last_strong:
        return DELETED
    if group.last_strong and group.last_strong >= now - ACTIVE_PERIOD:
        return ACTIVE
    return UNCERTAIN if has_strong else MARKETING


def find_subscription(dates, now):
    """Opisuje płatności z ostatnich 400 dni albo zwraca None.

    Cykl liczymy z całej historii: w 400 dniach mieszczą się najwyżej dwie
    płatności roczne.
    """
    payments = _merge_payments(dates)
    recent = [date for date in payments if date >= now - SUBSCRIPTION_PERIOD]
    if not recent:
        return None
    return Subscription(len(recent), recent[-1], find_cycle(payments))


def _merge_payments(dates):
    """Sortuje daty i łączy te, które dzieli najwyżej SAME_PAYMENT_DAYS dni."""
    merged = []
    for date in sorted(dates):
        if not merged or (date - merged[-1]).days > SAME_PAYMENT_DAYS:
            merged.append(date)
    return merged


def find_cycle(payments):
    """Określa cykl, gdy pasują do niego co najmniej 2/3 odstępów."""
    gaps = [(later - earlier).days for earlier, later in zip(payments, payments[1:])]
    if not gaps:
        return "nieznany"
    for name, low, high in (("miesięczny", 25, 36), ("roczny", 350, 380)):
        fitting = sum(low <= gap <= high for gap in gaps)
        if fitting * 3 >= len(gaps) * 2:
            return name
    return "nieregularny"


def mask_codes(subject):
    """Zastępuje gwiazdkami kody i dłuższe numery w temacie."""
    # Znaki niewidoczne (Cf) usuwamy najpierw: mogłyby rozdzielić cyfry kodu.
    text = remove_invisible(subject)
    for pattern in CODE_PATTERNS:
        text = pattern.sub("***", text)
    return text


def remove_invisible(text):
    """Usuwa znaki niewidoczne, także odwracające kierunek tekstu."""
    return "".join(char for char in text if unicodedata.category(char) != "Cf")


def mark_invisible(domain):
    """Pokazuje znaki niewidoczne w domenie jako \ufffd.

    Nie usuwamy ich, bo podrobiona domena wyglądałaby jak prawdziwa.
    """
    return "".join("\ufffd" if unicodedata.category(c) == "Cf" else c for c in domain)


def _most_common(names):
    """Zwraca najczęstszą nazwę, przy remisie pierwszą alfabetycznie."""
    if not names:
        return ""
    return remove_invisible(min(names, key=lambda name: (-names[name], name)))


def _warnings(domain, group):
    """Buduje listę ostrzeżeń dla domeny."""
    warnings = []
    if group.suspicious:
        warnings.append(f"podejrzane: {group.suspicious}/{group.messages}")
    if group.spam == group.messages:
        warnings.append("tylko spam")
    if not domain.isascii() or "xn--" in domain:
        # Np. litera z cyrylicy wygląda jak łacińska i udaje znaną domenę.
        warnings.append("nietypowe znaki w domenie")
    return tuple(warnings)


def _earlier(current, date):
    """Zwraca wcześniejszą z dat; None oznacza brak daty."""
    return min(filter(None, (current, date)), default=None)


def _later(current, date):
    """Zwraca późniejszą z dat; None oznacza brak daty."""
    return max(filter(None, (current, date)), default=None)
