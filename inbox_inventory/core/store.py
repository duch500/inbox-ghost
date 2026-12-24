"""Baza SQLite: firmy, adresy, pisma i ustawienia.

Każda zmiana jest zapisywana od razu, więc pracę można przerwać w dowolnej
chwili.
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from inbox_inventory.core.errors import AppError

VERSION = 3
SCHEMA = """
CREATE TABLE companies (
    domain TEXT PRIMARY KEY,
    root TEXT NOT NULL,                      -- domena rejestrowana
    name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    evidence TEXT NOT NULL DEFAULT '[]',     -- JSON
    first_seen TEXT NOT NULL DEFAULT '',
    last_seen TEXT NOT NULL DEFAULT '',
    messages INTEGER NOT NULL DEFAULT 0,
    subscription TEXT NOT NULL DEFAULT 'null',
    warnings TEXT NOT NULL DEFAULT '[]',
    subject TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT '',       -- '' delete limit keep junk
    template TEXT NOT NULL DEFAULT '',       -- '' = wynika z decyzji
    language TEXT NOT NULL DEFAULT '',       -- '' = dobierana
    scope TEXT NOT NULL DEFAULT '',          -- zdanie zawężające pismo
    brands TEXT NOT NULL DEFAULT '',
    todo TEXT NOT NULL DEFAULT '',           -- co zrobić przed wysłaniem
    todo_done INTEGER NOT NULL DEFAULT 0,
    checked INTEGER NOT NULL DEFAULT 0       -- potwierdzone: nic nie przepadnie
);
CREATE TABLE contacts (
    domain TEXT PRIMARY KEY,
    channel TEXT NOT NULL,                   -- email form letter none
    email TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',            -- źródło albo formularz
    source TEXT NOT NULL,                    -- user datenanfragen website
    source_date TEXT NOT NULL,
    quality TEXT NOT NULL DEFAULT '',
    approved_email TEXT NOT NULL DEFAULT '', -- zatwierdzenie dotyczy tego adresu
    approved_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE letters (
    domain TEXT NOT NULL,
    kind TEXT NOT NULL,                      -- first reminder
    root TEXT NOT NULL,
    template TEXT NOT NULL,
    state TEXT NOT NULL,
    address TEXT NOT NULL DEFAULT '',
    draft_id TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    trial INTEGER NOT NULL DEFAULT 0,
    method TEXT NOT NULL DEFAULT '',         -- gmail manual
    changed_at TEXT NOT NULL,
    sent_at TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',        -- skrót treści szkicu
    UNIQUE (domain, kind)
);
CREATE TABLE send_log (                      -- tylko dopisywanie
    sent_at TEXT NOT NULL,
    domain TEXT NOT NULL,
    root TEXT NOT NULL,
    address TEXT NOT NULL,
    kind TEXT NOT NULL
);
CREATE TABLE protected (domain TEXT PRIMARY KEY);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def now():
    """Zwraca bieżący czas UTC jako tekst, który da się porównywać."""
    return stamp(datetime.now(timezone.utc))


def stamp(moment):
    """Zapisuje chwilę w UTC z dokładnością do sekundy."""
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def opened(paths):
    """Otwiera bazę (tworzy ją za pierwszym razem) i zawsze zamyka."""
    paths.create()
    # isolation_level=None: każda zmiana trafia na dysk od razu.
    db = sqlite3.connect(paths.database, isolation_level=None, timeout=15)
    try:
        db.row_factory = sqlite3.Row
        _prepare(db)
        yield db
    finally:
        db.close()


def _prepare(db):
    """Tworzy tabele w nowej bazie i odmawia pracy z bazą z nowszego programu."""
    if db.execute("PRAGMA user_version").fetchone()[0] == VERSION:
        return
    with transaction(db):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > VERSION:
            raise AppError("error.newer_database")
        if version == 0:
            for statement in SCHEMA.split(";\n"):
                db.execute(statement)
        if version == 1:
            # Dawne "nie ruszaj" to dziś "zostaw", z tą samą blokadą.
            db.execute("UPDATE companies SET decision = 'keep' WHERE decision = 'protect'")
        if version in (1, 2):
            db.execute("ALTER TABLE letters ADD COLUMN content TEXT NOT NULL DEFAULT ''")
        db.execute(f"PRAGMA user_version = {VERSION}")


@contextmanager
def transaction(db):
    """Kilka zmian naraz: albo wszystkie, albo żadna."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def get_setting(db, key, default=""):
    """Zwraca ustawienie albo wartość domyślną."""
    row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(db, key, value):
    """Zapisuje ustawienie."""
    db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))


def company(db, domain):
    """Zwraca firmę albo zgłasza błąd."""
    row = db.execute("SELECT * FROM companies WHERE domain = ?", (domain,)).fetchone()
    if row is None:
        raise AppError("error.unknown_company", domain=domain)
    return row


def contact(db, domain):
    """Zwraca kontakt firmy albo None."""
    return db.execute("SELECT * FROM contacts WHERE domain = ?", (domain,)).fetchone()


def letter(db, domain, kind="first"):
    """Zwraca pismo firmy albo None."""
    return db.execute(
        "SELECT * FROM letters WHERE domain = ? AND kind = ?", (domain, kind)
    ).fetchone()


def update(db, table, domain, **fields):
    """Zmienia pola wiersza. Nazwy pól pochodzą wyłącznie z kodu programu."""
    names = ", ".join(f"{name} = ?" for name in fields)
    db.execute(f"UPDATE {table} SET {names} WHERE domain = ?", (*fields.values(), domain))


def save_letter(db, company_row, kind="first", **fields):
    """Wstawia pismo albo zmienia jego pola."""
    domain = company_row["domain"]
    fields["changed_at"] = now()
    if letter(db, domain, kind):
        names = ", ".join(f"{name} = ?" for name in fields)
        db.execute(
            f"UPDATE letters SET {names} WHERE domain = ? AND kind = ?",
            (*fields.values(), domain, kind),
        )
        return
    fields.update(domain=domain, kind=kind, root=company_row["root"])
    marks = ", ".join("?" * len(fields))
    db.execute(
        f"INSERT INTO letters ({', '.join(fields)}) VALUES ({marks})", tuple(fields.values())
    )


def record_sent(db, company_row, address, kind="first", sent_at=None, **fields):
    """Oznacza pismo jako wysłane i dopisuje je do dziennika."""
    sent_at = sent_at or now()
    with transaction(db):
        save_letter(
            db, company_row, kind, state="sent", sent_at=sent_at, address=address, error="", **fields
        )
        db.execute(
            "INSERT INTO send_log VALUES (?, ?, ?, ?, ?)",
            (sent_at, company_row["domain"], company_row["root"], address.lower(), kind),
        )


def sent_last_day(db, moment=None):
    """Liczy pisma z ostatnich 24 godzin, także ręczne.

    Dolicza też otwarte i te o nieznanym wyniku, bo mogły wyjść.
    """
    since = stamp((moment or datetime.now(timezone.utc)) - timedelta(hours=24))
    query = (
        "SELECT (SELECT COUNT(*) FROM send_log WHERE sent_at > ?)"
        " + (SELECT COUNT(*) FROM letters WHERE changed_at > ? AND (state = 'opened'"
        " OR (state = 'in_progress' AND kind = 'first')))"
    )
    return db.execute(query, (since, since)).fetchone()[0]


def from_json(value):
    """Odczytuje pole zapisane jako JSON."""
    return json.loads(value)
