"""Pilnuje najważniejszej zasady: dane zostają na tym komputerze."""

import ast
import contextlib
import io
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import inbox_inventory
from inbox_inventory.__main__ import main
from inbox_inventory.core import cases, companies, importing, store
from inbox_inventory.core.paths import Paths
from synthetic_mbox import sample_mbox

PACKAGE = Path(inbox_inventory.__file__).parent

# Lista dozwolonych jest pewniejsza niż lista zakazanych: każdy nowy moduł
# wymaga świadomego dopisania tutaj.
ALLOWED_MODULES = {
    "argparse",
    "base64",
    "collections",
    "csv",
    "dataclasses",
    "datetime",
    "email.errors",
    "email.header",
    "email.utils",
    "hashlib",
    "json",
    "pathlib",
    "re",
    "sys",
    "unicodedata",
}
# Rdzeń programu (core) też nie łączy się z internetem. Dodatkowo potrzebuje
# bazy danych, blokady pliku i składania wiadomości.
CORE_MODULES = ALLOWED_MODULES | {
    "contextlib",
    "email.message",
    "fcntl",
    "functools",
    "locale",
    "msvcrt",
    "os",
    "random",
    "sqlite3",
    "string",
    "typing",
    "urllib.parse",
}
# Te części łączą się z siecią albo otwierają okno. Analiza nie może ich używać.
ONLINE_PARTS = ("net", "window", "cli.py", "demo.py")
ONLINE_NAMES = ("inbox_inventory.net", "inbox_inventory.window",
                "inbox_inventory.cli", "inbox_inventory.demo")
# make_msgid pyta system o nazwę hosta, reszta pozwala obejść listę modułów.
FORBIDDEN_NAMES = {"make_msgid", "__import__", "eval", "exec", "compile"}
BLOCKED_EVENTS = ("socket.", "subprocess.", "os.system", "os.exec", "os.spawn",
                  "os.startfile", "os.posix_spawn", "webbrowser.")

_guard = {"active": False, "events": []}


def _audit(event, _args):
    """Python zgłasza tu operacje systemowe. Sieć i procesy są blokowane."""
    if _guard["active"] and event.startswith(BLOCKED_EVENTS):
        _guard["events"].append(event)
        raise RuntimeError(f"Zablokowano: {event}")


# Takiej funkcji nie da się odłączyć, dlatego włącza ją dopiero _guard.
sys.addaudithook(_audit)


@contextlib.contextmanager
def guarded():
    """Włącza blokadę i oddaje listę wykrytych zdarzeń."""
    _guard.update(active=True, events=[])
    try:
        yield _guard["events"]
    finally:
        _guard["active"] = False


def imported_modules(tree):
    """Zwraca nazwy modułów importowanych w pliku."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield "." * node.level + (node.module or "")


def used_names(tree):
    """Zwraca użyte nazwy: zmienne i importy (np. eval, make_msgid)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, ast.alias):
            yield node.name


class NoNetworkTest(unittest.TestCase):
    """Sprawdza kod źródłowy i zachowanie działającego programu."""

    def offline_files(self):
        """Oddaje (plik, drzewo) dla każdego modułu poza częścią sieciową."""
        for path in PACKAGE.rglob("*.py"):
            if path.relative_to(PACKAGE).parts[0] not in ONLINE_PARTS:
                yield path, ast.parse(path.read_text(encoding="utf-8"))

    def test_source_uses_only_allowed_modules(self):
        files = list(self.offline_files())
        self.assertGreaterEqual(len(files), 15)
        for path, tree in files:
            with self.subTest(path.name):
                modules = {m for m in imported_modules(tree)
                           if m.split(".")[0] != "inbox_inventory"}
                allowed = CORE_MODULES if path.parent.name == "core" else ALLOWED_MODULES
                self.assertEqual(modules - allowed, set())
                self.assertEqual(set(used_names(tree)) & FORBIDDEN_NAMES, set())

    def test_offline_code_does_not_import_network_code(self):
        for path, tree in self.offline_files():
            modules = {m for m in imported_modules(tree) if m.startswith(ONLINE_NAMES)}
            names = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                     and n.module == "inbox_inventory" for a in n.names}
            with self.subTest(path.name):
                # Punkt startowy musi umieć uruchomić okno i polecenia.
                expected = {"inbox_inventory.cli"} if path.name == "__main__.py" else set()
                self.assertLessEqual(modules, expected)
                self.assertEqual(names & {"net", "window", "cli", "demo"}, set())

    def test_analysis_in_window_does_not_touch_network(self):
        with tempfile.TemporaryDirectory() as folder, store.opened(Paths(Path(folder))) as db:
            base = companies.load()
            with guarded() as events:
                result = importing.import_stream(db, io.BytesIO(sample_mbox()))
                cases.refresh_contacts(db, base)
        self.assertEqual((result["messages"], events), (6, []))

    def test_analysis_does_not_load_network_code(self):
        # W Pythonie 3.11 sama biblioteka email ładuje moduł socket (dla
        # make_msgid, którego nie używamy). Liczy się to, co dokłada nasz kod.
        # Bezpośredni import socket wykrywa test_source_uses_only_allowed_modules.
        code = ("import sys, email.message, email.utils; before = set(sys.modules);"
                "import inbox_inventory.core.importing, inbox_inventory.__main__;"
                "print([m for m in set(sys.modules) - before if m.startswith('inbox_inventory.net')"
                " or m in ('socket', 'ssl', 'http.client', 'urllib.request')])")
        result = subprocess.run([sys.executable, "-c", code], cwd=PACKAGE.parent,
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "[]")

    def test_report_template_has_no_network_code(self):
        page = (PACKAGE / "report_template.html").read_text(encoding="utf-8")
        forbidden = ("http:", "https:", "src=", "href=", "action=", "@import", "url(",
                     "fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon",
                     "import(", "window.open", "location", "localStorage",
                     "sessionStorage", "indexedDB", "document.cookie", "innerHTML",
                     "outerHTML =", "insertAdjacentHTML", "document.write", "eval(")
        for text in forbidden:
            with self.subTest(text):
                self.assertNotIn(text, page)

    def test_full_run_does_not_touch_network(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.mbox"
            path.write_bytes(sample_mbox())
            with guarded() as events, contextlib.redirect_stdout(io.StringIO()):
                code = main([str(path), "--out", folder])
        self.assertEqual((code, events), (0, []))

    def test_guard_really_blocks(self):
        with guarded() as events, self.assertRaises(RuntimeError):
            socket.socket()
        self.assertEqual(events, ["socket.__new__"])


if __name__ == "__main__":
    unittest.main()
