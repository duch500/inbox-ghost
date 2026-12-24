"""Testy uruchamiania z wiersza poleceń."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from inbox_inventory.__main__ import main
from inbox_inventory.classify import RulesError
from synthetic_mbox import sample_mbox


class MainTest(unittest.TestCase):
    """Każdy test działa we własnym katalogu tymczasowym."""

    language = "pl"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.mbox = self.folder / "test.mbox"
        self.out = self.folder / "wyniki"

    def run_main(self, my_address="ja@example.org"):
        """Uruchamia program i zwraca (kod, stdout, stderr)."""
        stdout, stderr = io.StringIO(), io.StringIO()
        args = [str(self.mbox), "--out", str(self.out), "--my-address", my_address]
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            with mock.patch("inbox_inventory.__main__.system_language", return_value=self.language):
                code = main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_english_messages(self):
        self.language = "en"
        self.mbox.write_bytes(sample_mbox())
        _, stdout, _ = self.run_main()
        for text in ("Messages: 6", "ordinary email: 4", "probably active: ", "Saved: "):
            self.assertIn(text, stdout)
        self.assertNotRegex(stdout.replace(str(self.out), ""), "[ąćęłńóśźż]")

    def test_prints_counts_only_and_writes_only_to_out(self):
        self.mbox.write_bytes(sample_mbox())
        code, stdout, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("Wiadomości: 6", stdout)
        self.assertNotIn("@", stdout)
        files = {path for path in self.folder.rglob("*") if path.is_file()}
        self.assertEqual(files, {self.mbox, self.out / "accounts.csv", self.out / "report.html"})
        self.assertEqual(self.mbox.read_bytes(), sample_mbox())

    def test_out_that_is_a_file_is_reported(self):
        self.mbox.write_bytes(sample_mbox())
        self.out.write_text("zajete")
        code, _, stderr = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("Nie można zapisać wyników", stderr)
        self.assertEqual(self.out.read_text(), "zajete")

    def test_prints_signal_counts(self):
        self.mbox.write_bytes(sample_mbox())
        _, stdout, _ = self.run_main()
        self.assertIn("rejestracja lub weryfikacja adresu: 1", stdout)
        self.assertIn("newsletter: 1", stdout)
        self.assertIn("zwykły mail: 4", stdout)

    def test_own_messages_are_skipped(self):
        self.mbox.write_bytes(sample_mbox())
        _, stdout, _ = self.run_main(my_address="news@example.pl")
        self.assertIn("Pominięte własne wiadomości: 1", stdout)
        self.assertIn("newsletter: 0", stdout)

    def test_broken_rules_are_reported(self):
        self.mbox.write_bytes(sample_mbox())
        target = "inbox_inventory.__main__.load_rules"
        with mock.patch(target, side_effect=RulesError("test")):
            code, _, stderr = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("Błąd w rules.json: test", stderr)

    def test_missing_file(self):
        code, _, stderr = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("Nie można odczytać pliku", stderr)

    def test_file_without_messages(self):
        self.mbox.write_bytes(b"zwykly tekst\n")
        code, _, stderr = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("Nie znaleziono wiadomości", stderr)


if __name__ == "__main__":
    unittest.main()
