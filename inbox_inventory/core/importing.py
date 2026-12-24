"""Analiza MBOX i zapis firm do bazy. Działa bez internetu.

Używa tego samego czytania, klasyfikacji i grupowania co raport HTML.
"""

import json
from datetime import datetime, timezone

from inbox_inventory import aggregate
from inbox_inventory.classify import classify, is_own_message, load_rules
from inbox_inventory.core.errors import AppError
from inbox_inventory.core import store
from inbox_inventory.reader import ReadStats, read_stream
from inbox_inventory.report import format_date

STATUS_CODES = {
    aggregate.ACTIVE: "active",
    aggregate.UNCERTAIN: "uncertain",
    aggregate.MARKETING: "marketing",
    aggregate.DELETED: "deleted",
}
CYCLE_CODES = {"miesięczny": "monthly", "roczny": "yearly", "nieregularny": "irregular"}


def import_stream(db, stream, my_address="", moment=None):
    """Czyta strumień MBOX i zapisuje firmy. Zwraca liczniki.

    Decyzje, adresy i historia firm, które już są w bazie, zostają bez zmian.
    Zapis następuje dopiero po przeczytaniu całości.
    """
    rules = load_rules()
    stats = ReadStats()
    inventory = aggregate.Inventory(rules, moment or datetime.now(timezone.utc))
    own = [my_address] if my_address else []
    for message in read_stream(stream, stats):
        if not is_own_message(message, own):
            inventory.add(message, classify(message, rules))
    if stats.messages == 0:
        raise AppError("error.not_mbox")
    accounts = inventory.accounts()
    new = _save(db, accounts, rules)
    return {
        "messages": stats.messages,
        "companies": len(accounts),
        "new": new,
        "errors": stats.decode_errors + stats.date_errors,
    }


def _save(db, accounts, rules):
    """Dodaje nowe firmy i odświeża ślady znanych. Zwraca liczbę nowych."""
    new = 0
    with store.transaction(db):
        for account in accounts:
            root = aggregate.registered_domain(account.domain, rules.two_part_suffixes)
            added = db.execute(
                "INSERT OR IGNORE INTO companies (domain, root) VALUES (?, ?)",
                (account.domain, root),
            )
            new += added.rowcount
            store.update(db, "companies", account.domain, **_fields(account))
    return new


def _fields(account):
    """Zamienia konto z analizy na pola tabeli."""
    return {
        "name": account.sender_name,
        "status": STATUS_CODES[account.status],
        "evidence": json.dumps(account.evidence),
        "first_seen": format_date(account.first_seen),
        "last_seen": format_date(account.last_seen),
        "messages": account.messages,
        "subscription": json.dumps(_subscription(account.subscription)),
        "warnings": json.dumps(_warnings(account), ensure_ascii=False),
        "subject": account.sample_subject,
    }


def _subscription(subscription):
    """Zapisuje płatności bez polskich opisów, bo okno ma dwa języki."""
    if subscription is None:
        return None
    return {
        "payments": subscription.payments,
        "last": format_date(subscription.last),
        "cycle": CYCLE_CODES.get(subscription.cycle, "unknown"),
    }


def _warnings(account):
    """Zamienia ostrzeżenia na kody."""
    codes = {"podejrzane": "suspicious", "tylko spam": "spam", "nietypowe": "odd_domain"}
    return [
        code for text in account.warnings for start, code in codes.items() if text.startswith(start)
    ]
