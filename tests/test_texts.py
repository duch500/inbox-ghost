"""Każdy komunikat istnieje w obu językach, a strona okna nie ma zakazanego kodu."""

import re
import unittest
from pathlib import Path

import inbox_inventory
from inbox_inventory.core import texts

PACKAGE = Path(inbox_inventory.__file__).parent
CODE = re.compile(r"[\"'`]((?:error|log|obstacle|cli|state|decision|settings|app)\.[a-z_.0-9]+)[\"'`]")
JS_CALL = re.compile(r"\bt\(\s*\"([a-z_.0-9]+)\"")


class TextsTest(unittest.TestCase):
    """Brakujący tekst pokazałby użytkownikowi sam kod."""

    def test_both_languages_with_same_fields(self):
        for key, entry in texts.all_texts().items():
            with self.subTest(key):
                self.assertEqual(set(entry), {"pl", "en"})
                self.assertTrue(entry["pl"] and entry["en"])
                fields = [sorted(re.findall(r"\{\w+\}", entry[name])) for name in ("pl", "en")]
                self.assertEqual(*fields)

    def test_codes_used_in_python_exist(self):
        used = set()
        for path in PACKAGE.rglob("*.py"):
            used.update(CODE.findall(path.read_text(encoding="utf-8")))
        self.assertGreater(len(used), 60)
        self.assertEqual(used - set(texts.all_texts()) - {"app.js", "app.css"}, set())

    def test_every_obstacle_has_text(self):
        source = (PACKAGE / "core" / "cases.py").read_text(encoding="utf-8")
        codes = set(re.findall(r'return "([a-z_]+)"', source))
        codes |= set(re.findall(r'reason = "([a-z_]+)"', source))
        states = re.findall(r"state_(\w+)", " ".join(texts.all_texts()))
        self.assertGreater(len(codes), 10)
        self.assertEqual({f"obstacle.{code}" for code in codes} - set(texts.all_texts()), set())
        self.assertEqual(len(states), 9)

    def test_texts_used_in_window_exist(self):
        script = (PACKAGE / "window" / "app.js").read_text(encoding="utf-8")
        used = set(JS_CALL.findall(script))
        self.assertGreater(len(used), 100)
        self.assertEqual(used - set(texts.all_texts()), set())

    def test_window_has_no_unsafe_code_or_foreign_files(self):
        for name in ("app.js", "index.html", "app.css"):
            source = (PACKAGE / "window" / name).read_text(encoding="utf-8")
            for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                        "localStorage", "sessionStorage", "@import", "url(", "style="):
                with self.subTest(file=name, code=bad):
                    self.assertNotIn(bad, source)
        page = (PACKAGE / "window" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'(?:src|href)="([^"]+)"', page), ["/app.css", "/app.js"])


if __name__ == "__main__":
    unittest.main()
