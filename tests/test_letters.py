"""Treść pism, budowa wiadomości i linki do ręcznej wysyłki."""

import email
import email.policy
import unittest
from urllib.parse import parse_qs, unquote, urlsplit

from core_helpers import ME, NAME
from inbox_inventory.core import letters
from inbox_inventory.core.errors import AppError

WHO = (ME, NAME)


def company(domain="a.example", decision="delete", **fields):
    """Firma jako słownik: letters nie potrzebuje bazy."""
    return {"domain": domain, "decision": decision, "template": "", "language": "",
            "scope": "", "brands": "", **fields}


class TextTest(unittest.TestCase):
    """Wszystkie szablony w obu językach."""

    def test_every_template_is_complete(self):
        for name in letters.ALL_TEMPLATES:
            for language in ("pl", "en"):
                for narrowed in (False, True):
                    with self.subTest(name=name, language=language, narrowed=narrowed):
                        subject, body = letters.fill(
                            name, language, narrowed, email=ME, full_name=NAME, extra="")
                        self.assertTrue(subject and ME in body and body.endswith(NAME + "\n"))
                        for mark in ("$", "[", "  ", "Subject:"):
                            self.assertNotIn(mark, body)
                        article = "art. 7 ust. 3 RODO" if language == "pl" else "Article 7(3) GDPR"
                        self.assertIn(article, body)

    def test_deletion_works_without_account(self):
        _, polish = letters.compose(company(language="pl"), WHO)
        self.assertIn("w tym konta, jeśli istnieje.", polish)
        self.assertIn("danych przetwarzanych poza kontem", polish)
        _, english = letters.compose(company(), WHO)
        self.assertIn("including my account if one exists.", english)

    def test_scope_narrows_letter(self):
        _, body = letters.compose(company(language="pl", scope="Tylko rekrutacja."), WHO)
        self.assertIn("Tylko rekrutacja.", body)
        self.assertNotIn("poza kontem", body)
        _, body = letters.compose(
            company(language="pl", template="intermediary", scope="Tylko X."), WHO)
        self.assertNotIn("w tym konta", body)

    def test_objection_does_not_delete_account(self):
        subject, body = letters.compose(company(decision="limit", language="pl"), WHO)
        self.assertTrue(subject.startswith("Sprzeciw"))
        self.assertIn("To nie jest wniosek o usunięcie konta.", body)

    def test_language_choice(self):
        self.assertEqual(letters.choose_language(company("a.pl")), "pl")
        self.assertEqual(letters.choose_language(company("a.example")), "en")
        self.assertEqual(letters.choose_language(company("a.pl"), "en"), "en")
        self.assertEqual(letters.choose_language(company("a.pl", language="pl"), "en"), "pl")

    def test_dollar_in_name_is_plain_text(self):
        _, body = letters.compose(company(), (ME, "Jan $email"))
        self.assertTrue(body.endswith("Jan $email\n"))


class MessageTest(unittest.TestCase):
    """Jeden odbiorca i brak dopisanych nagłówków."""

    def test_header_injection(self):
        cases = [
            ((ME, NAME), "iod@a.example\nBcc: x@b.example", "T"),
            ((ME, NAME + "\r\nBcc: x@b.example"), "iod@a.example", "T"),
            ((ME, NAME), "iod@a.example", "T\nBcc: x@b.example"),
            ((ME, NAME), "iod@a.example, x@b.example", "T"),
            ((ME, NAME), "Biuro <iod@a.example>", "T"),
        ]
        for who, recipient, subject in cases:
            with self.subTest(recipient=recipient), self.assertRaises(AppError):
                letters.build_message(who, recipient, subject, "treść")

    def test_polish_characters_survive(self):
        message = letters.build_message(
            (ME, "Żaneta Gęślą"), "iod@a.example", "Usunięcie – źdźbło", "Zażółć gęślą jaźń\n")
        raw = message.as_bytes()
        raw.decode("ascii")
        read = email.message_from_bytes(raw, policy=email.policy.default)
        self.assertEqual(read["Subject"], "Usunięcie – źdźbło")
        self.assertEqual(read["From"].addresses[0].display_name, "Żaneta Gęślą")
        self.assertEqual(read.get_content(), "Zażółć gęślą jaźń\n")
        self.assertEqual((read["Cc"], read["Bcc"]), (None, None))


class LinkTest(unittest.TestCase):
    """Link ma całą treść albo nie powstaje wcale."""

    def test_links_carry_whole_text(self):
        for name in letters.ALL_TEMPLATES:
            for language in ("pl", "en"):
                subject, body = letters.fill(name, language, email=ME, full_name=NAME, extra="")
                query = parse_qs(urlsplit(
                    letters.gmail_link("a+b@c.example", subject, body)).query)
                self.assertEqual((query["to"], query["su"], query["body"]),
                                 (["a+b@c.example"], [subject], [body]))
                link = letters.mailto_link("a@c.example", subject, body)
                if link:
                    self.assertTrue(unquote(link).endswith(body.replace("\n", "\r\n")))

    def test_longest_letter_does_not_fit_in_mailto(self):
        subject, body = letters.fill("deletion", "pl", email=ME, full_name=NAME, extra="")
        self.assertEqual(letters.mailto_link("a@c.example", subject, body), "")
        self.assertTrue(letters.gmail_link("a@c.example", subject, body))
        self.assertEqual(letters.gmail_link("a@c.example", subject, body * 5), "")

    def test_recipient_cannot_add_fields(self):
        link = letters.mailto_link("a?bcc=x&y@c.example", "T", "B")
        self.assertEqual(list(parse_qs(urlsplit(link).query)), ["subject", "body"])


if __name__ == "__main__":
    unittest.main()
