"""Wspólne przygotowanie testów rdzenia: baza tymczasowa i udawany Gmail."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from inbox_inventory.core import cases, companies, sending, store, texts
from inbox_inventory.core.errors import DraftMissing
from inbox_inventory.core.paths import Paths

ME = "jan.testowy@example.com"
NAME = "Jan Testowy"


class FakeGmail:
    """Udawany Gmail. Błędy: {numer wywołania: wyjątek}."""

    def __init__(self, address=ME, send_errors=None, create_errors=None):
        self.account = address
        self.drafts, self.mail = {}, []
        self.created = self.send_calls = 0
        self.send_errors = send_errors or {}
        self.create_errors = create_errors or {}

    def ready(self):
        """Logowanie jest zawsze ważne."""

    def address(self):
        return self.account

    def create_draft(self, message):
        self.created += 1
        if self.created in self.create_errors:
            raise self.create_errors[self.created]
        draft_id = f"d{self.created}"
        self.drafts[draft_id] = message
        return draft_id

    def send_draft(self, draft_id):
        self.send_calls += 1
        if self.send_calls in self.send_errors:
            raise self.send_errors[self.send_calls]
        if draft_id not in self.drafts:
            raise DraftMissing("error.draft_missing")
        self.mail.append(self.drafts.pop(draft_id))

    def recipients(self):
        """Adresaci wysłanych pism, w kolejności."""
        return [message["To"] for message in self.mail]


def base_of(*records):
    """Buduje małą bazę firm z rekordów {pole: wartość}."""
    empty = {"d": [], "n": "", "e": "", "f": "", "m": "", "c": ["all"], "k": [],
             "q": "verified", "s": "https://firma.example/privacy"}
    return companies.CompanyBase(
        {"date": "2026-01-02", "records": [{**empty, **record} for record in records]}
    )


class CoreCase(unittest.TestCase):
    """Każdy test ma własny folder danych. Bez sieci i bez Gmaila."""

    def setUp(self):
        polish = mock.patch.object(texts, "system_language", return_value="pl")
        polish.start()
        self.addCleanup(polish.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.paths = Paths(Path(folder.name) / "dane")
        opened = store.opened(self.paths)
        self.db = opened.__enter__()
        self.addCleanup(opened.__exit__, None, None, None)
        store.set_setting(self.db, "email", ME)
        store.set_setting(self.db, "full_name", NAME)
        self.base = base_of()
        self.log, self.waits = [], []
        self.stop = False

    def add(self, domain, decision="delete", email=None, approve=True, **fields):
        """Dodaje firmę z adresem; domyślnie gotową do wysłania."""
        self.db.execute("INSERT INTO companies (domain, root) VALUES (?, ?)", (domain, domain))
        store.update(self.db, "companies", domain, decision=decision, **fields)
        cases.set_contact(self.db, domain, "email", email or f"iod@{domain}")
        if approve:
            store.update(self.db, "contacts", domain, approved_email=email or f"iod@{domain}")

    def unlock(self):
        store.set_setting(self.db, sending.UNLOCKED, "1")

    def job(self, gmail):
        def wait(seconds):
            self.waits.append(seconds)
            return self.stop
        return sending.Job(
            db=self.db, paths=self.paths, base=self.base, connect=lambda: gmail,
            report=lambda code, **params: self.log.append((code, params)), wait=wait,
        )

    def send(self, gmail, limit=None):
        return sending.send(self.job(gmail), limit)

    def state(self, domain, kind="first"):
        letter = store.letter(self.db, domain, kind)
        return letter["state"] if letter else None

    def obstacle(self, domain, for_sending=False):
        context = cases.load_context(self.db, self.base)
        return cases.obstacle(context, store.company(self.db, domain), for_sending)
