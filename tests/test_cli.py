"""Wiersz poleceń: ta sama logika i te same blokady co w oknie."""

import contextlib
import io
import unittest
from datetime import datetime, timezone
from unittest import mock

from core_helpers import ME, NAME, CoreCase, FakeGmail
from inbox_inventory import __main__, cli, demo
from inbox_inventory.core import cases, sending, store
from inbox_inventory.net.services import Services
from synthetic_mbox import accounts_mbox


class CliTest(CoreCase):
    """Polecenia z udawanymi usługami."""

    def setUp(self):
        super().setUp()
        self.gmail = FakeGmail()
        self.asked = []

        def look_up_many(domains, stopped):
            self.asked += domains
            return iter(())
        self.services = Services(
            connect=lambda: self.gmail, read_client=lambda text: ("a", "b"), login=lambda *_: None,
            logout=lambda: None, saved_client=lambda: None, look_up_many=look_up_many,
            update_base=lambda paths: 5, open_browser=lambda url: None)

    def run_cli(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with mock.patch.object(cli.time, "sleep"):
                result = cli.main(list(argv), self.paths, self.services)
        self.assertEqual(result, code, err.getvalue())
        return out.getvalue() + err.getvalue()

    def test_whole_path(self):
        mbox = self.paths.root / "test.mbox"
        mbox.write_bytes(accounts_mbox(datetime.now(timezone.utc)))
        self.assertIn("Znaleziono firm: 3", self.run_cli("import", str(mbox)))
        self.run_cli("decide", "delete", "dawne.test")
        self.run_cli("address", "dawne.test", "--email", "iod@dawne.test")
        self.assertIn("iod@dawne.test", self.run_cli("preview", "dawne.test"))
        self.assertIn("Zatwierdzono: 1", self.run_cli("approve", "--all"))
        self.assertIn("zablokowana", self.run_cli("send", "--really", code=2))
        self.run_cli("trial")
        self.run_cli("unlock", "WYSYŁAJ")
        self.assertIn("Na sucho", self.run_cli("send"))
        self.assertEqual(self.gmail.mail, [])
        self.assertIn("Wysłane: dawne.test", self.run_cli("send", "--really", "--limit", "1"))
        self.assertEqual(self.gmail.recipients(), ["iod@dawne.test"])
        self.run_cli("mark", "replied", "dawne.test")
        self.assertIn("dawne.test", self.run_cli("status", "--list"))

    def test_approve_all_skips_risky(self):
        self.add("bank.example", approve=False, checked=1)
        self.run_cli("approve", "--all")
        self.assertFalse(cases.approved(store.contact(self.db, "bank.example")))

    def test_website_lookup_needs_consent(self):
        self.db.execute("INSERT INTO companies (domain, root, decision)"
                        " VALUES ('a.test', 'a.test', 'delete')")
        self.run_cli("find", code=1)
        self.assertEqual(self.asked, [])
        self.run_cli("find", "--allow")
        self.assertEqual(self.asked, ["a.test"])

    def test_errors_in_both_languages(self):
        self.assertIn("Nie ma firmy", self.run_cli("preview", "brak.test", code=2))
        self.assertIn("There is no company",
                      self.run_cli("--lang", "en", "preview", "brak.test", code=2))

    def test_settings_cannot_unlock_sending(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["set", sending.UNLOCKED, "1"], self.paths, self.services)

    def test_delete_data_needs_confirmation(self):
        self.run_cli("delete-data", code=1)
        self.assertTrue(self.paths.database.exists())
        self.db.close()
        self.run_cli("delete-data", "--yes")
        self.assertFalse(self.paths.database.exists())

    def test_no_personal_data_in_output(self):
        self.add("a.example")
        output = self.run_cli("status", "--list") + self.run_cli("send") + self.run_cli("trial")
        self.assertNotIn(ME, output)
        self.assertNotIn(NAME, output)


class StartTest(unittest.TestCase):
    """Dawne polecenie nadal tworzy raport."""

    def test_report_or_command(self):
        with mock.patch.object(__main__, "main", return_value=7) as report:
            self.assertEqual(__main__.start(["x.mbox", "--out", "wyniki"]), 7)
            self.assertEqual(__main__.start(["x.mbox", "--out=wyniki"]), 7)
        self.assertEqual(report.call_count, 2)
        with mock.patch.object(cli, "main", return_value=0) as command:
            __main__.start([])
            __main__.start(["status"])
        self.assertEqual([call.args[0] for call in command.call_args_list], [[], ["status"]])


class DemoTest(unittest.TestCase):
    """Demo ma ponad 500 wymyślonych firm i nie dotyka prawdziwych danych."""

    def test_demo_data(self):
        with demo.prepared() as (folder, paths, base), store.opened(paths) as db:
            rows = db.execute("SELECT * FROM companies").fetchall()
            self.assertGreaterEqual(len(rows), 500)
            self.assertTrue(all(row["domain"].endswith(".example") for row in rows))
            self.assertEqual(len(sending.reminders(db, base)), 1)
            self.assertTrue(paths.root.is_relative_to(folder))
            text = " ".join(row["name"] for row in rows)
            self.assertIn("<img", text)
        self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main()
