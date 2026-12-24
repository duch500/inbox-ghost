"""Lokalny serwer: kto może z nim rozmawiać i co dostaje."""

import http.client
import io
import json
import threading
import time
import unittest
from datetime import datetime, timezone

from core_helpers import ME, NAME, CoreCase, FakeGmail
from inbox_inventory.core import sending, store
from inbox_inventory.core.errors import AppError
from inbox_inventory.net.services import Services
from inbox_inventory.window.api import Api
from inbox_inventory.window.server import Window
from synthetic_mbox import accounts_mbox


class WindowCase(CoreCase):
    """Prawdziwy serwer na 127.0.0.1 z udawanymi usługami."""

    def setUp(self):
        super().setUp()
        self.gmail = FakeGmail()
        self.looked_up = []

        def look_up_many(domains, stopped):
            for domain in domains:
                self.looked_up.append(domain)
                yield domain, {"found": True, "email": f"iod@{domain}", "in_context": True,
                               "url": f"https://{domain}/privacy"}
        self.logged_out = []
        self.services = Services(
            connect=lambda: self.gmail, read_client=lambda text: ("a", "b"),
            login=lambda *_: None, logout=lambda: self.logged_out.append(1),
            saved_client=lambda: None, look_up_many=look_up_many, update_base=lambda paths: 0,
            open_browser=lambda url: None, demo=True)
        self.api = Api(self.paths, self.services, pause=lambda a, b: 0)
        self.window = Window(self.api)
        threading.Thread(target=self.window.serve_forever, daemon=True).start()
        self.addCleanup(self.window.server_close)
        self.addCleanup(self.window.shutdown)
        self.token = self.window.start_token
        self.origin = f"http://{self.window.host}"

    def request(self, method, path, body=None, **headers):
        connection = http.client.HTTPConnection(*self.window.server_address, timeout=10)
        try:
            names = {name.replace("_", "-"): value for name, value in headers.items()}
            connection.request(method, path, body, names)
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def good_headers(self, **changes):
        headers = {"Cookie": f"{self.window.cookie}={self.window.session}",
                   "Origin": self.origin, "X_CSRF": self.window.csrf, **changes}
        return {name: value for name, value in headers.items() if value is not None}

    def post(self, name, data=None, **changes):
        status, _, body = self.request(
            "POST", f"/api/{name}", json.dumps(data or {}), **self.good_headers(**changes))
        return status, json.loads(body) if body.startswith(b"{") else body

    def finish_job(self):
        end = time.monotonic() + 10
        while self.api.job.running and time.monotonic() < end:
            time.sleep(0.01)
        self.assertFalse(self.api.job.running)
        return self.api.job.state()


class AccessTest(WindowCase):
    """Obca strona ani program bez sekretu nie wejdą."""

    def test_only_local_address(self):
        self.assertEqual(self.window.server_address[0], "127.0.0.1")

    def test_start_link_works_once(self):
        status, headers, _ = self.request("GET", f"/start?token={self.token}")
        self.assertEqual((status, headers["Location"]), (303, "/"))
        self.assertIn("HttpOnly; SameSite=Strict", headers["Set-Cookie"])
        self.assertEqual(self.request("GET", f"/start?token={self.token}")[0], 403)
        self.assertEqual(self.request("GET", "/start?token=")[0], 403)
        self.assertEqual(self.request("GET", "/start")[0], 403)

    def test_files_need_session(self):
        for path in ("/", "/app.js", "/app.css", "/texts.json"):
            self.assertEqual(self.request("GET", path)[0], 403)
            status, headers, _ = self.request("GET", path, Cookie=self.good_headers()["Cookie"])
            self.assertEqual(status, 200)
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
            self.assertEqual(headers["Cache-Control"], "no-store")
        cookie = self.good_headers()["Cookie"]
        for path in ("/../server.py", "/server.py", "/api/state", "/%2e%2e/server.py"):
            self.assertEqual(self.request("GET", path, Cookie=cookie)[0], 404)

    def test_every_header_is_checked(self):
        self.assertEqual(self.post("state")[0], 200)
        bad = {
            "Host": ("obca.test", f"localhost:{self.window.server_port}", "127.0.0.1"),
            "Origin": (None, "null", "https://obca.test", "http://127.0.0.1:1"),
            "Cookie": (None, "", f"{self.window.cookie}=zle"),
            "X_CSRF": (None, "", "zle", "ł"),
            "Sec_Fetch_Site": ("cross-site", "same-site"),
        }
        for name, values in bad.items():
            for value in values:
                if value == "ł":
                    value = "ł".encode("utf-8")
                with self.subTest(name=name, value=value):
                    self.assertEqual(self.post("state", **{name: value})[0], 403)

    def test_bad_requests(self):
        for body, status in ((b"[]", 400), (b"{", 400), (b'{"a":1}', 409)):
            result = self.request("POST", "/api/nieznane", body, **self.good_headers())
            self.assertEqual(result[0], status)
        for name in ("decide", "contact", "options", "approve", "send", "open", "mark"):
            with self.subTest(name):
                self.assertIn(self.post(name)[0], (400, 409))
        self.assertEqual(
            self.request("POST", "/api/state", b"x" * 2_000_001, **self.good_headers())[0], 413)


class FlowTest(WindowCase):
    """Cztery kroki przez prawdziwe zapytania."""

    def ok(self, name, data=None):
        status, result = self.post(name, data)
        self.assertEqual(status, 200, result)
        return result

    def company(self, domain):
        return next(c for c in self.ok("state")["companies"] if c["domain"] == domain)

    def test_whole_path(self):
        self.ok("settings", {"email": ME, "full_name": NAME})
        status, _, body = self.request(
            "POST", "/import", accounts_mbox(datetime.now(timezone.utc)), **self.good_headers())
        self.assertEqual((status, json.loads(body)["result"]["companies"]), (200, 3))
        previous = self.ok("decide", {"changes": {"dawne.test": "delete", "bank.test": "keep"}})
        self.assertEqual(previous["previous"], {"dawne.test": "", "bank.test": ""})
        self.assertEqual(self.company("dawne.test")["obstacle"], "no_address")
        self.ok("contact", {"domain": "dawne.test", "channel": "email", "email": "iod@dawne.test"})
        self.assertIn("iod@dawne.test", self.ok("preview", {"domain": "dawne.test"})["to"])
        result = self.ok("approve", {"addresses": {"dawne.test": "iod@dawne.test"}, "batch": True})
        self.assertEqual(result["done"], ["dawne.test"])
        self.assertEqual(self.post("send", {"limit": 5})[0], 200)
        self.assertEqual(self.finish_job()["error"]["code"], "error.locked")
        self.ok("trial")
        self.finish_job()
        self.assertEqual(self.post("unlock", {"word": "nie"})[0], 409)
        self.ok("unlock", {"word": "WYSYŁAJ"})
        self.ok("send", {"limit": 5})
        self.assertIsNone(self.finish_job()["error"])
        self.assertEqual(self.gmail.recipients(), ["iod@dawne.test"])
        letter = self.company("dawne.test")["letter"]
        self.assertEqual((letter["state"], letter["overdue"]), ("sent", False))

    def test_lookup_only_after_consent(self):
        self.db.execute("INSERT INTO companies (domain, root, decision)"
                        " VALUES ('a.test', 'a.test', 'delete')")
        self.assertEqual(self.post("lookup")[1]["code"], "error.lookup_off")
        self.assertEqual(self.looked_up, [])
        self.ok("settings", {"web_lookup": "1"})
        self.ok("lookup")
        self.finish_job()
        company = self.company("a.test")
        self.assertEqual((company["contact"]["source"], company["approved"]), ("website", False))

    def test_settings_are_checked(self):
        for data in ({"email": "x"}, {"language": "de"}, {"welcome": "tak"}, {"guide": "1"}, {"sending_unlocked": "1"},
                     {"full_name": "Jan\nBcc: x"}):
            with self.subTest(data):
                self.assertEqual(self.post("settings", data)[0], 409)
        self.assertFalse(sending.is_unlocked(self.db))

    def test_wrong_types_are_refused_without_server_error(self):
        self.add("a.test")
        values = [None, True, -1, 1.5, 10**30, [], ["a"], [[]], {}, {"a": 1}, "\ud800", "x" * 30_000,
                  "a\nb", "'; DROP TABLE companies;--", float("inf")]
        for value in values:
            requests = [
                ("decide", {"changes": value}), ("decide", {"changes": {"a.test": value}}),
                ("contact", {"domain": value, "channel": "email", "email": "x@a.test"}),
                ("contact", {"domain": "a.test", "channel": "email", "email": value}),
                ("contact", {"domain": "a.test", "channel": "form", "url": value}),
                ("options", {"domain": "a.test", "options": {"todo_done": [value]}}),
                ("options", {"domain": "a.test", "options": {"scope": [value]}}),
                ("settings", {"full_name": [value]}), ("send", {"limit": value}),
                ("approve", {"addresses": value, "batch": True}),
                ("approve", {"addresses": {}, "batch": [value]}), ("unapprove", {"domains": [value]}),
                ("preview", {"domain": value}), ("open", {"domain": value, "how": "copy"}),
                ("mark", {"domain": "a.test", "what": value}), ("client_file", {"text": [value]}),
                ("protect", {"domain": value, "add": True}), ("lookup", {"nieznane": value}),
            ]
            for name, data in requests:
                with self.subTest(name=name, value=str(value)[:20]):
                    status, _ = self.post(name, data)
                    if status == 200:  # cofnięcie zatwierdzenia nieistniejącej firmy nic nie robi
                        self.assertIn(name, ("unapprove", "decide", "approve"))
                    else:
                        self.assertIn(status, (400, 409))
        self.assertEqual(store.contact(self.db, "a.test")["email"], "iod@a.test")
        self.assertEqual(store.company(self.db, "a.test")["scope"], "")

    def test_address_from_pasted_text(self):
        self.add("a.test")
        page = ("Kontakt: sklep@a.test " + "x " * 400 + "<b>Inspektor ochrony danych</b>: iod [at] a.test, "
                "<script>alert(1)</script>")
        found = self.ok("find_address", {"domain": "a.test", "page": page})["addresses"]
        self.assertEqual(found[0], {"email": "iod@a.test", "privacy": True})
        self.assertEqual({item["email"] for item in found}, {"iod@a.test", "sklep@a.test"})
        self.assertEqual(self.ok("find_address", {"domain": "a.test", "page": "nic"})["addresses"], [])
        for page in (None, 5, ["a"], "x" * 500_001):
            self.assertEqual(self.post("find_address", {"domain": "a.test", "page": page})[0], 409)
        started = time.monotonic()  # długi, złośliwy tekst nie zatrzymuje programu
        for page in ("a@" * 250_000, "a." * 250_000, "[at] " * 100_000, "x@y." * 125_000):
            self.ok("find_address", {"domain": "a.test", "page": page})
        self.assertLess(time.monotonic() - started, 10)

    def test_deeply_nested_json(self):
        body = "[" * 200_000
        self.assertEqual(self.request("POST", "/api/state", body, **self.good_headers())[0], 400)

    def test_hidden_characters_are_refused(self):
        self.add("a.test")
        for char in "\x00\n\x85\u200b\u202e\u2066\ufeff":
            with self.subTest(char=repr(char)):
                self.assertEqual(self.post("settings", {"full_name": f"Jan{char}X"})[0], 409)
                self.assertEqual(
                    self.post("options", {"domain": "a.test", "options": {"brands": f"A{char}B"}})[0], 409)

    def test_daily_limit_setting(self):
        self.ok("settings", {"daily_limit": "60"})
        self.assertEqual((self.ok("state")["daily_limit"], self.ok("state")["budget"]), (60, 60))
        for value in ("0", "-5", "201", "4.5", "1e2", "", "x", "٤٠", "9" * 30):
            with self.subTest(value):
                status, result = self.post("settings", {"daily_limit": value})
                self.assertEqual((status, result["code"]), (409, "error.bad_number"))
        self.assertEqual(self.ok("state")["daily_limit"], 60)
        for value in (0, 201, "abc", True):
            self.assertEqual(self.post("send", {"limit": value})[0], 409)

    def test_wrong_files_are_refused_early(self):
        files = {"error.archive_file": b"PK\x03\x04" + b"x" * 100, "error.not_mbox": b"\0" * 100}
        for code, start in files.items():
            stream = io.BytesIO(start + b"x" * 30_000_000)
            result = self.api.import_mbox(stream, 30_000_104)
            self.assertEqual(result["error"]["code"], code)
            self.assertLess(stream.tell(), 200_000)  # reszty nie czytamy
        stream = io.BytesIO(b"tekst\n" * 5_000_000)
        self.assertEqual(self.api.import_mbox(stream, 30_000_000)["error"]["code"], "error.not_mbox")
        self.assertLess(stream.tell(), 11_000_000)
        with self.assertRaises(AppError) as error:
            self.api.import_mbox(stream, 10**13)
        self.assertEqual(error.exception.code, "error.file_too_big")

    def test_one_job_at_a_time_and_stop(self):
        release = threading.Event()
        self.api.job.start("test", release.wait)
        self.assertEqual(self.post("trial")[1]["code"], "error.busy")
        self.assertEqual(self.post("delete_data")[1]["code"], "error.busy")
        self.ok("stop")
        self.assertTrue(self.api.job.stopped())
        release.set()

    def test_state_cannot_be_marked_during_sending(self):
        self.add("a.test")
        with sending.exclusive(self.paths):
            status, result = self.post("mark", {"domain": "a.test", "what": "sent"})
        self.assertEqual((status, result["code"]), (409, "error.busy"))

    def test_unexpected_error_hides_details(self):
        def broken():
            raise RuntimeError(f"tajne {ME}")
        self.api.job.start("test", broken)
        self.assertNotIn(ME, json.dumps(self.finish_job()))

    def test_broken_upload_changes_nothing(self):
        connection = http.client.HTTPConnection(*self.window.server_address, timeout=10)
        connection.putrequest("POST", "/import", skip_host=True)
        connection.putheader("Host", self.window.host)
        for name, value in self.good_headers().items():
            connection.putheader(name.replace("_", "-"), value)
        connection.putheader("Content-Length", "1000000")
        connection.endheaders(accounts_mbox(datetime.now(timezone.utc)))
        connection.sock.shutdown(1)
        connection.getresponse().read()
        connection.close()
        self.assertEqual(self.api.job.error["code"], "error.upload_broken")
        self.assertEqual(self.ok("state")["companies"], [])

    def test_delete_data(self):
        self.db.close()
        self.ok("delete_data")
        self.assertEqual((self.logged_out, self.api.finished), ([1], True))
        self.assertFalse(self.paths.database.exists())

    def test_delete_data_without_password_storage(self):
        def broken():
            raise RuntimeError("magazyn")
        self.services.logout = broken
        self.db.close()
        self.assertEqual(self.ok("delete_data")["token"], "failed")
        self.assertFalse(self.paths.database.exists())


if __name__ == "__main__":
    unittest.main()
