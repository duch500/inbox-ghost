"""Testy grupowania, statusu, subskrypcji i ostrzeżeń."""

import dataclasses
import io
import unittest
from datetime import datetime, timedelta, timezone

from inbox_inventory import aggregate
from inbox_inventory.aggregate import (
    Inventory,
    find_subscription,
    is_suspicious,
    mask_codes,
    registered_domain,
)
from inbox_inventory.classify import classify, load_rules
from inbox_inventory.reader import MessageHeaders, ReadStats, read_stream
from synthetic_mbox import accounts_mbox

NOW = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
# Zmyślone domeny zamiast prawdziwych z rules.json.
RULES = dataclasses.replace(
    load_rules(),
    free_mail_domains=frozenset({"poczta.test"}),
    two_part_suffixes=frozenset({"com.test"}),
)
FAILED = ("mx.google.com; dmarc=fail",)

REGISTRATION = "Dziękujemy za rejestrację"
PAYMENT = "Faktura"
CLOSURE = "Twoje konto zostało usunięte"


def mail(subject, days_ago=10, sender="a@sklep.test", name="Sklep", labels=(), auth=()):
    """Buduje wiadomość sprzed podanej liczby dni (None: bez daty)."""
    date = None if days_ago is None else NOW - timedelta(days=days_ago)
    return MessageHeaders(name, sender, "", subject, date, False, auth, labels)


def build(*messages):
    """Zwraca (konta, inventory) dla podanych wiadomości."""
    inventory = Inventory(RULES, NOW)
    for message in messages:
        inventory.add(message, classify(message, RULES))
    return inventory.accounts(), inventory


class StatusTest(unittest.TestCase):
    """Status w kolejności ze specyfikacji."""

    def assert_status(self, expected, *messages):
        self.assertEqual(build(*messages)[0][0].status, expected)

    def test_active_period_boundary(self):
        self.assert_status(aggregate.ACTIVE, mail(REGISTRATION, 730))
        self.assert_status(aggregate.UNCERTAIN, mail(REGISTRATION, 731))

    def test_marketing(self):
        self.assert_status(aggregate.MARKETING, mail("Nowości"))

    def test_closure_after_strong_signal(self):
        messages = [mail(REGISTRATION, 100), mail(CLOSURE, 50)]
        self.assert_status(aggregate.DELETED, *messages)
        self.assert_status(aggregate.DELETED, *reversed(messages))

    def test_marketing_after_closure_does_not_matter(self):
        self.assert_status(aggregate.DELETED, mail(CLOSURE, 50), mail("Wróć do nas", 1))

    def test_strong_signal_after_closure(self):
        self.assert_status(aggregate.ACTIVE, mail(CLOSURE, 50), mail(REGISTRATION, 10))

    def test_closure_without_strong_signal(self):
        self.assert_status(aggregate.DELETED, mail(CLOSURE, None))

    def test_strong_signal_without_usable_date(self):
        self.assert_status(aggregate.UNCERTAIN, mail(REGISTRATION, None))
        self.assert_status(aggregate.UNCERTAIN, mail(REGISTRATION, -400))


class TrustTest(unittest.TestCase):
    """Spam i podrobione wiadomości nie są dowodem."""

    def test_untrusted_messages_are_counted_but_not_evidence(self):
        for extra in ({"labels": ("Spam",)}, {"auth": FAILED}):
            with self.subTest(extra):
                accounts, _ = build(mail("Nowości", 20), mail(REGISTRATION, 1, name="Oszust", **extra))
                account = accounts[0]
                self.assertEqual(account.status, aggregate.MARKETING)
                self.assertEqual(account.evidence, ("mail",))
                self.assertEqual((account.messages, account.sender_name), (2, "Sklep"))
                self.assertEqual(account.sample_subject, "Nowości")

    def test_forged_closure_does_not_delete(self):
        accounts, _ = build(mail(REGISTRATION, 20), mail(CLOSURE, 1, auth=FAILED))
        self.assertEqual(accounts[0].status, aggregate.ACTIVE)

    def test_warnings(self):
        accounts, _ = build(mail("a", labels=("SPAM",)), mail("b", labels=("Spam",), auth=FAILED))
        self.assertEqual(accounts[0].warnings, ("podejrzane: 1/2", "tylko spam"))
        accounts, _ = build(mail("a", labels=("Spam",)), mail("b"))
        self.assertEqual(accounts[0].warnings, ())

    def test_unusual_domain_characters(self):
        for domain in ("b\u0430nk.test", "xn--bnk-7cd.test"):
            accounts, _ = build(mail("a", sender="a@" + domain))
            self.assertEqual(accounts[0].warnings, ("nietypowe znaki w domenie",))

    def test_invisible_character_in_domain_is_shown(self):
        accounts, _ = build(mail("a", sender="a@ba\u200bnk.test"))
        self.assertEqual(accounts[0].domain, "ba\ufffdnk.test")

    def test_authentication_results(self):
        cases = [
            ((), False),
            (("mx.google.com; spf=pass; dkim=pass; dmarc=pass",), False),
            (("mx.google.com; spf=pass; dkim=pass; dmarc=fail (p=NONE)",), True),
            (("mx.google.com; spf=fail; dkim=pass; dmarc=pass",), False),
            (("mx.google.com; spf=softfail (opis) smtp.mailfrom=a@b.test",), True),
            (("mx.google.com; dkim=fail; spf=fail; dmarc=none",), True),
            (("mx.google.com; dkim=fail; spf=pass",), False),
            (("mx.google.com; spf=neutral",), False),
            (("inny.test; dmarc=fail",), False),
            (("MX.Google.com; DMARC=FAIL", "mx.google.com; dmarc=pass"), True),
            (("mx.google.com; spf=fail (opis dmarc=pass)",), True),
        ]
        for headers, expected in cases:
            with self.subTest(headers):
                self.assertEqual(is_suspicious(headers), expected)


class GroupingTest(unittest.TestCase):
    """Domeny, darmowa poczta, wybór nazwy i tematu."""

    def test_registered_domain(self):
        cases = {
            "a@sklep.test": "sklep.test",
            "a@x.y.sklep.test": "sklep.test",
            "a@x.sklep.com.test": "sklep.com.test",
            "a@com.test": "com.test",
            "a@localhost": "localhost",
            '"b@bank.test"@sklep.test': "sklep.test",
            "": "",
        }
        for address, expected in cases.items():
            with self.subTest(address):
                self.assertEqual(registered_domain(address, RULES.two_part_suffixes), expected)

    def test_free_mail_keeps_only_trusted_account_signals(self):
        sender = {"sender": "a@poczta.test"}
        accounts, inventory = build(
            mail("Cześć", **sender),
            mail(PAYMENT, **sender),
            mail("Reset hasła", labels=("Spam",), **sender),
            mail("Nowe logowanie", **sender),
        )
        self.assertEqual(inventory.skipped_free_mail, 3)
        self.assertEqual((accounts[0].domain, accounts[0].messages), ("poczta.test", 1))

    def test_missing_sender_is_ignored(self):
        self.assertEqual(build(mail(PAYMENT, sender=""))[0], [])

    def test_dates_name_and_strongest_subject(self):
        accounts, _ = build(
            mail(REGISTRATION + " A", 300, name="Rzadka"),
            mail(REGISTRATION + " B", 200),
            mail("Nowości", 1),
        )
        account = accounts[0]
        self.assertEqual(account.sample_subject, REGISTRATION + " B")
        self.assertEqual(account.sender_name, "Sklep")
        self.assertEqual(account.first_seen, NOW - timedelta(days=300))
        self.assertEqual(account.last_seen, NOW - timedelta(days=1))

    def test_synthetic_file_end_to_end(self):
        messages = read_stream(io.BytesIO(accounts_mbox(NOW)), ReadStats())
        rows = {row.domain: row for row in build(*messages)[0]}
        self.assertEqual(set(rows), {"sklep.test", "dawne.test", "bank.test"})
        self.assertEqual(rows["sklep.test"].status, aggregate.ACTIVE)
        self.assertEqual(rows["sklep.test"].subscription.cycle, "miesięczny")
        self.assertEqual(rows["sklep.test"].sample_subject, "*** to kod weryfikacyjny")
        self.assertEqual(rows["dawne.test"].status, aggregate.DELETED)
        self.assertEqual(rows["bank.test"].evidence, ())
        self.assertEqual(rows["bank.test"].warnings, ("podejrzane: 1/1", "tylko spam"))


class SubscriptionTest(unittest.TestCase):
    """Liczba płatności i cykl."""

    def find(self, *days_ago):
        return find_subscription([NOW - timedelta(days=d) for d in days_ago], NOW)

    def test_no_recent_payment(self):
        self.assertIsNone(self.find())
        self.assertIsNone(self.find(401))

    def test_cycles(self):
        cases = [
            ((10,), 1, "nieznany"),
            ((10, 40, 71), 3, "miesięczny"),
            ((10, 375, 740), 2, "roczny"),
            ((10, 40, 200), 3, "nieregularny"),
        ]
        for days, count, cycle in cases:
            with self.subTest(days):
                result = self.find(*days)
                self.assertEqual((result.payments, result.cycle), (count, cycle))
                self.assertEqual(result.last, NOW - timedelta(days=10))

    def test_invoice_and_receipt_are_one_payment(self):
        result = self.find(41, 40, 11, 10)
        self.assertEqual((result.payments, result.cycle), (2, "miesięczny"))


class MaskTest(unittest.TestCase):
    """Kody nie mogą trafić do wyników."""

    def test_codes(self):
        cases = {
            "Kod: 1234": "Kod: ***",
            "G-123456 to kod": "G-*** to kod",
            "Kod 123 456": "Kod ***",
            "Kod 12-34-56": "Kod ***",
            "Kod 12\u200b34": "Kod ***",
            "Kod RF5K2": "Kod ***",
            "Nr 1234567890123": "Nr ***",
            "Rabat 20% na 3 pary, mp3": "Rabat 20% na 3 pary, mp3",
            "Zażółć": "Zażółć",
        }
        for subject, expected in cases.items():
            with self.subTest(subject):
                self.assertEqual(mask_codes(subject), expected)


if __name__ == "__main__":
    unittest.main()
