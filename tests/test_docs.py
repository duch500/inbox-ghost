"""Dokumentacja: działające odnośniki i nazwy przycisków zgodne z oknem."""

import re
import unittest
from pathlib import Path

from inbox_inventory.core import texts

ROOT = Path(__file__).parent.parent
PAGES = ("README.md", "README.pl.md", "docs/ADVANCED.md", "docs/ADVANCED.pl.md", "SECURITY.md",
         "THIRD_PARTY.md", "CHANGELOG.md")
# Przyciski i komunikaty, o których mówi README.
NAMES = ("send.mode_simple", "send.mode_gmail", "send.connect_button", "send.login_again",
         "settings.logout", "settings.delete", "simple.sent", "track.replied", "track.bounced",
         "track.retry", "track.really_sent", "track.undo", "guide.title", "decision.delete",
         "decision.limit", "decision.keep", "decision.junk")


def anchor(title):
    """Zamienia nagłówek na odnośnik tak jak GitHub."""
    return re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")


class DocsTest(unittest.TestCase):
    """README czytają osoby nietechniczne, więc musi zgadzać się z oknem."""

    def test_local_links(self):
        for name in PAGES:
            page = ROOT / name
            for target in re.findall(r"\]\(([^)]+)\)", page.read_text(encoding="utf-8")):
                if target.startswith("https://"):
                    continue
                path, _, part = target.partition("#")
                file = (page.parent / path).resolve() if path else page
                with self.subTest(page=name, link=target):
                    self.assertTrue(file.is_file())
                    if part:
                        titles = re.findall(r"^#+ (.+)$", file.read_text(encoding="utf-8"), re.M)
                        self.assertIn(part, [anchor(title) for title in titles])

    def test_button_names(self):
        for name, language in (("README.md", "en"), ("README.pl.md", "pl")):
            page = (ROOT / name).read_text(encoding="utf-8").lower()
            for key in NAMES:
                with self.subTest(page=name, key=key):
                    self.assertIn(texts.text(key, language).lower().rstrip("."), page)


if __name__ == "__main__":
    unittest.main()
