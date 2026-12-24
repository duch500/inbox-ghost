"""Testy zapisu CSV, także prób wstrzyknięcia formuł."""

import csv
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from inbox_inventory.aggregate import ACTIVE, Account, Subscription
from inbox_inventory.classify import ALL_SIGNALS
from inbox_inventory.report import COLUMNS, SIGNAL_LABELS, safe_cell, write_csv

DATE = datetime(2026, 5, 1, tzinfo=timezone.utc)


def account(**changes):
    """Buduje przykładowe konto."""
    values = {
        "domain": "sklep.test", "sender_name": "Żółty; \"sklep\"", "status": ACTIVE,
        "evidence": ("payment", "mail"), "first_seen": None, "last_seen": DATE,
        "messages": 2, "subscription": Subscription(1, DATE, "nieznany"),
        "warnings": (), "sample_subject": "Faktura",
    }
    return Account(**{**values, **changes})


class CsvTest(unittest.TestCase):
    """Zapis i ponowny odczyt pliku."""

    def write_and_read(self, *accounts):
        with tempfile.TemporaryDirectory() as folder:
            path = write_csv(accounts, Path(folder) / "nowy" / "katalog")
            raw = path.read_bytes()
        rows = list(csv.reader(raw.decode("utf-8-sig").splitlines(), delimiter=";"))
        return raw, rows

    def test_content(self):
        raw, rows = self.write_and_read(account())
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(rows[0], list(COLUMNS))
        self.assertEqual(rows[1], [
            "sklep.test", "Żółty; \"sklep\"", ACTIVE, "faktura lub płatność, zwykły mail",
            "", "2026-05-01", "2", "płatności: 1, ostatnia: 2026-05-01, cykl: nieznany",
            "", "Faktura",
        ])

    def test_formulas_are_neutralized(self):
        _, rows = self.write_and_read(account(
            domain="=x.test", sender_name="@SUM(1)", sample_subject="=1+1"))
        self.assertEqual((rows[1][0], rows[1][1], rows[1][9]), ("'=x.test", "'@SUM(1)", "'=1+1"))

    def test_safe_cell(self):
        for text in ("=a", "+a", "-a", "@a", "\ta", "\ra", " =a", "＝a"):
            with self.subTest(text):
                self.assertEqual(safe_cell(text), "'" + text)
        self.assertEqual(safe_cell("a=b"), "a=b")

    def test_every_signal_has_label(self):
        self.assertEqual(set(SIGNAL_LABELS), ALL_SIGNALS)


if __name__ == "__main__":
    unittest.main()
