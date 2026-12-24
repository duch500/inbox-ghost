"""Testy raportu HTML, przede wszystkim odporności na XSS."""

import json
import re
import tempfile
import unittest
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from inbox_inventory.aggregate import STATUS_ORDER
from inbox_inventory.report import (
    COLUMNS,
    HTML_TEMPLATE,
    REQUESTS,
    REQUESTS_DIR,
    SIGNAL_LABELS,
    load_requests,
    script_hash,
    write_html,
)
from test_report import account

CREATED = datetime(2026, 6, 1, tzinfo=timezone.utc)
ATTACKS = (
    "</script><script>alert(1)</script>",
    "<img src=x onerror=alert(1)>",
    "<!--<script>",
    "\"'><svg onload=alert(1)>",
    "__DATA__ __SCRIPT_HASH__ {email_konta} $&",
    "\u2028\u2029 \\u003c",
)


class TagCollector(HTMLParser):
    """Zbiera znaczniki tak, jak widzi je parser HTML."""

    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, attrs))


def render(*accounts):
    """Zapisuje raport w katalogu tymczasowym i zwraca jego treść."""
    with tempfile.TemporaryDirectory() as folder:
        path = write_html(accounts, load_requests(), CREATED, Path(folder) / "nowy")
        return path.read_bytes().decode("utf-8")


def tags(page):
    """Zwraca wszystkie znaczniki strony."""
    collector = TagCollector()
    collector.feed(page)
    return collector.tags


def embedded_data(page):
    """Odczytuje dane wstawione do raportu."""
    return json.loads(re.search(r'type="application/json">(.*?)</script>', page, re.S)[1])


class XssTest(unittest.TestCase):
    """Złośliwe dane nie mogą zmienić budowy strony."""

    def test_attacks_do_not_change_page_structure(self):
        clean = tags(render(account()))
        for attack in ATTACKS:
            with self.subTest(attack):
                page = render(account(domain=attack, sender_name=attack,
                                      sample_subject=attack, warnings=(attack,)))
                self.assertEqual(tags(page), clean)
                row = embedded_data(page)["accounts"][0]
                values = (row["domain"], row["name"], row["subject"], row["warnings"][0])
                self.assertEqual(values, (attack,) * 4)

    def test_csp_allows_only_our_script(self):
        page = render(account(sample_subject=ATTACKS[0]))
        policy = dict(tags(page)[3][1])["content"]
        self.assertIn("default-src 'none'", policy)
        self.assertIn(f"script-src '{script_hash(page)}'", policy)
        self.assertIn("form-action 'none'; base-uri 'none'", policy)

    def test_new_report_has_no_decisions(self):
        data = embedded_data(render(account()))
        self.assertEqual((data["saved"], data["accounts"][0]["decision"]), ("", ""))

    def test_file_uses_unix_newlines(self):
        # Przeglądarka liczy skrót po zamianie CRLF na LF.
        self.assertNotIn("\r", render(account()))


class TranslationTest(unittest.TestCase):
    """Każdy tekst z Pythona i ze strony ma tłumaczenie na angielski."""

    def test_all_texts_are_translated(self):
        page = HTML_TEMPLATE.read_text(encoding="utf-8")
        dictionary = page.partition("const ENGLISH = {")[2].partition("\n};")[0]
        known = set(re.findall(r'^  "([^"]+)": "[^"]+",$', dictionary, re.M))
        needed = {*STATUS_ORDER, *SIGNAL_LABELS.values(), *COLUMNS}
        needed.update(label for _, label, _, _ in REQUESTS)
        needed.update(re.findall(r'data-text="([^"]+)"', page))
        needed.update(re.findall(r'\bt\("([^"]+)"\)', page))
        needed.update(["miesięczny", "roczny", "nieregularny", "nieznany"])
        needed.update(["podejrzane", "tylko spam", "nietypowe znaki w domenie"])
        self.assertEqual(needed - known, set())


class RequestsTest(unittest.TestCase):
    """Szablony żądań trafiają do raportu bez zmian."""

    def test_every_file_is_used_and_unchanged(self):
        requests = load_requests()
        files = list(REQUESTS_DIR.glob("*/*.txt"))
        self.assertEqual(len(files), len(requests) * 2)
        texts = set()
        for item in requests:
            for language, prefix in (("pl", "Temat"), ("en", "Subject")):
                part = item[language]
                texts.add(f"{prefix}: {part['subject']}\n\n{part['body']}")
        self.assertEqual(texts, {f.read_text(encoding="utf-8").strip() for f in files})

    def test_only_known_fields(self):
        known = {"{firma}", "{email_konta}", "{data}", "{imie_nazwisko}"}
        text = json.dumps(load_requests())
        self.assertEqual(set(re.findall(r"\{[a-z_]+\}", text)), known)


if __name__ == "__main__":
    unittest.main()
