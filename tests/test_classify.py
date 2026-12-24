"""Testy klasyfikacji, także tematów mylących."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from inbox_inventory.classify import (
    DEFAULT_RULES,
    RulesError,
    classify,
    is_own_message,
    load_rules,
    normalize,
)
from inbox_inventory.reader import MessageHeaders

RULES = load_rules()


def message(subject, newsletter=False, sender="kontakt@example.com"):
    """Buduje odczytaną wiadomość z podanym tematem."""
    return MessageHeaders("Firma", sender, "", subject, None, newsletter, (), ())


class SubjectTest(unittest.TestCase):
    """Temat -> oczekiwane sygnały."""

    def assert_signals(self, cases):
        for subject, *expected in cases:
            with self.subTest(subject=subject):
                self.assertEqual(classify(message(subject), RULES), tuple(expected))

    def test_strong_signals(self):
        self.assert_signals([
            ("123456 to Twój kod weryfikacyjny", "login_code"),
            ("Your one-time code: 123456", "login_code"),
            ("Zresetuj swoje hasło", "password_reset"),
            ("Your password was changed", "password_reset"),
            ("Nowe logowanie na Twoje konto", "login_alert"),
            ("New sign-in from Windows", "login_alert"),
            ("Potwierdź swój adres e-mail", "registration"),
            ("Please verify your email address", "registration"),
            ("Faktura nr 1/2024", "payment"),
            ("Your receipt from Example", "payment"),
        ])

    def test_closure(self):
        self.assert_signals([
            ("Twoje konto zostało usunięte", "closure"),
            ("Potwierdzenie usunięcia konta", "closure"),
            ("Your account has been deleted", "closure"),
        ])

    def test_closure_requests_and_warnings_are_not_closure(self):
        self.assert_signals([
            ("Potwierdź usunięcie konta", "mail"),
            ("Confirm account deletion", "mail"),
            ("Otrzymaliśmy prośbę o usunięcie konta", "mail"),
            ("Twoje konto zostanie usunięte za 30 dni", "mail"),
            ("Your account will be deleted", "mail"),
            ("Twoje konto nie zostało usunięte", "mail"),
            ("Your linked account has been deleted", "mail"),
        ])

    def test_closure_hides_other_signals(self):
        self.assert_signals([
            ("Konto zostało usunięte, faktura końcowa", "closure"),
        ])

    def test_misleading_subjects(self):
        self.assert_signals([
            ("Twój kod rabatowy -20%", "mail"),
            ("Kod weryfikacyjny do odbioru paczki", "mail"),
            ("Potwierdzenie rejestracji na webinar", "mail"),
            ("Confirm your email to get our newsletter", "mail"),
            ("Security alert: critical vulnerability", "mail"),
            ("Płatność nieudana - faktura 12", "mail"),
            ("Darmowy szablon: faktura VAT", "mail"),
            ("Rachunek sumienia", "mail"),
            ("Potwierdź adres dostawy", "mail"),
        ])

    def test_word_boundaries(self):
        self.assert_signals([
            ("Fakturator 3.0 już jest", "mail"),
            ("Invoices made easy", "mail"),
        ])

    def test_replies_are_plain_mail(self):
        self.assert_signals([
            ("Re: faktura", "mail"),
            ("ODP: Faktura za wrzesień", "mail"),
            ("Re-verify your email", "registration"),
        ])

    def test_two_signals_are_sorted_by_weight(self):
        self.assert_signals([
            ("Aktywuj konto, kod weryfikacyjny 1234", "registration", "login_code"),
        ])

    def test_empty_subject(self):
        self.assert_signals([("", "mail"), ("!!!", "mail")])


class OtherSignalsTest(unittest.TestCase):
    """Newsletter i własne wiadomości."""

    def test_newsletter(self):
        self.assertEqual(classify(message("Nowości", True), RULES), ("newsletter",))

    def test_newsletter_header_does_not_hide_strong_signal(self):
        signals = classify(message("Faktura 1", True), RULES)
        self.assertEqual(signals, ("payment", "newsletter"))

    def test_own_message(self):
        own = message("Test", sender="ja@example.org")
        self.assertTrue(is_own_message(own, ["inny@example.org", " JA@Example.org "]))
        self.assertFalse(is_own_message(own, []))

    def test_missing_sender_is_not_own(self):
        self.assertFalse(is_own_message(message("Test", sender=""), ["ja@example.org"]))


class NormalizeTest(unittest.TestCase):
    """Porównywanie bez wielkości liter i polskich znaków."""

    def test_polish_letters(self):
        self.assertEqual(normalize("ZAŻÓŁĆ gęślą jaźń"), " zazolc gesla jazn ")

    def test_punctuation_and_email(self):
        self.assertEqual(normalize("[E-mail]:  adres!"), " email adres ")

    def test_invisible_characters_are_removed(self):
        self.assertEqual(normalize("fak\u200btu\u00adra"), " faktura ")


class RulesFileTest(unittest.TestCase):
    """Plik reguł jest edytowalny, więc błędy muszą być wykryte."""

    def load_changed(self, change):
        """Zmienia kopię reguł i wczytuje ją z pliku tymczasowego."""
        data = copy.deepcopy(json.loads(DEFAULT_RULES.read_text(encoding="utf-8")))
        change(data)
        return self.load_text(json.dumps(data))

    def load_text(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rules.json"
            path.write_text(text, encoding="utf-8-sig")
            return load_rules(path)

    def test_file_with_bom_and_new_phrase(self):
        rules = self.load_changed(lambda d: d["phrases"]["payment"]["pl"].append("Żółty kwit"))
        self.assertEqual(classify(message("zolty KWIT"), rules), ("payment",))

    def test_broken_files(self):
        changes = {
            "brak sekcji": lambda d: d.pop("weights"),
            "literówka": lambda d: d["weights"].update(paymnet=1),
            "brak sygnału": lambda d: d["phrases"].pop("closure"),
            "pusta fraza": lambda d: d["phrases"]["closure"]["pl"].append(" - "),
            "tekst zamiast listy": lambda d: d["exclude"].update(payment="zwrot"),
            "zły typ domen": lambda d: d.update(free_mail_domains="x.test"),
            "waga nie jest liczbą": lambda d: d["weights"].update(mail="dużo"),
        }
        for name, change in changes.items():
            with self.subTest(name), self.assertRaises(RulesError):
                self.load_changed(change)

    def test_invalid_json(self):
        for text in ("{", "[]", "null"):
            with self.subTest(text), self.assertRaises(RulesError):
                self.load_text(text)


if __name__ == "__main__":
    unittest.main()
