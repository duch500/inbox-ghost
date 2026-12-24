"""Działania okna. Każde wywołuje te same funkcje z core/ co wiersz poleceń."""

import html
import random
import threading
from datetime import datetime

from inbox_inventory.core import cases, companies, importing, letters, paths, sending, store, texts
from inbox_inventory.core.errors import AppError
from inbox_inventory.net import web

SETTINGS = ("email", "full_name", "letter_language", "language", "theme", "web_lookup", "mode",
            "welcome", "guide", "daily_limit")
CHOICES = {
    "letter_language": ("auto", "pl", "en"),
    "language": ("pl", "en"),
    "theme": ("", "light", "dark"),
    "web_lookup": ("", "1"),
    "mode": ("", "gmail", "simple"),
    "welcome": ("", "1"),  # 1: powitanie już było
    "guide": ("", "off"),
}
LOG_LIMIT = 200
# Największa skrzynka, jaką przyjmujemy. Plik jest czytany w locie, bez kopii.
MAX_MBOX = 200 * 1024 ** 3
# Jedyne pola, jakie przyjmuje okno, z typem i największą długością.
TEXT_FIELDS = {"domain": 253, "channel": 20, "email": 254, "url": 2000, "how": 20, "kind": 20,
               "what": 20, "word": 50, "text": 20_000, "page": 500_000}
FLAGS = ("batch", "add")
MAX_ITEMS = 100_000


def check_fields(data):
    """Sprawdza typy i rozmiary danych z okna, zanim trafią do programu."""
    for name, value in data.items():
        if name in TEXT_FIELDS:
            correct = isinstance(value, str) and len(value) <= TEXT_FIELDS[name]
        elif name in FLAGS:
            correct = isinstance(value, bool)
        elif name == "domains":
            correct = isinstance(value, list) and _short_texts(value)
        elif name in ("changes", "addresses"):
            correct = isinstance(value, dict) and _short_texts([*value, *value.values()])
        elif name == "options":
            correct = isinstance(value, dict) and all(
                isinstance(item, (str, bool)) for item in value.values())
        else:
            correct = name == "limit"  # Liczbę sprawdza sending.check_number.
        if not correct:
            raise AppError("error.bad_value")


def _short_texts(items):
    """Sprawdza, czy to rozsądnie długa lista krótkich tekstów."""
    return len(items) <= MAX_ITEMS and all(
        isinstance(item, str) and len(item) <= 254 for item in items)


class Background:
    """Jedno zadanie w tle naraz: import, wysyłka, szukanie adresów."""

    def __init__(self):
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.name, self.running, self.done, self.total = "", False, 0, 0
        self.log, self.error, self.result = [], None, None

    def begin(self, name, total=0):
        """Zajmuje miejsce na zadanie albo zgłasza, że inne jeszcze trwa."""
        with self._lock:
            if self.running:
                raise AppError("error.busy")
            self._stop.clear()
            self.name, self.running, self.done, self.total = name, True, 0, total
            self.log, self.error, self.result = [], None, None

    def finish(self, action):
        """Wykonuje zadanie i zapamiętuje wynik albo błąd."""
        try:
            self.result = action()
        except AppError as error:
            self.error = {"code": error.code, "params": error.params}
        except Exception as error:
            # Bez treści wyjątku: mogłaby zawierać dane użytkownika.
            self.error = {"code": "error.unexpected", "params": {"reason": type(error).__name__}}
        finally:
            self.running = False

    def start(self, name, action, total=0):
        """Uruchamia zadanie w osobnym wątku."""
        self.begin(name, total)
        threading.Thread(target=self.finish, args=(action,), daemon=True).start()

    def report(self, code, **params):
        """Dopisuje wiersz postępu."""
        self.log = [*self.log, {"code": code, "params": params}][-LOG_LIMIT:]

    def stop(self):
        """Prosi zadanie o zakończenie przed następnym krokiem."""
        self._stop.set()

    def stopped(self):
        """Sprawdza, czy użytkownik kazał przerwać."""
        return self._stop.is_set()

    def wait(self, seconds):
        """Czeka i zwraca True, gdy trzeba przerwać."""
        return self._stop.wait(seconds)

    def state(self):
        """Zwraca postęp dla okna."""
        names = ("name", "running", "done", "total", "log", "error", "result")
        return {name: getattr(self, name) for name in names}


class Api:
    """Stan jednego uruchomionego okna i jego działania."""

    def __init__(self, data_paths, services, pause=random.uniform):
        self.paths = data_paths
        self.services = services
        self.base = companies.load(data_paths)
        self.job = Background()
        self.pause = pause
        self.finished = False
        self._client = None
        self._connected = None

    def call(self, name, data):
        """Wykonuje działanie o podanej nazwie. Lista nazw jest zamknięta."""
        actions = {
            "state": self.state, "job": self.job_state, "settings": self.settings,
            "decide": self.decide, "contact": self.contact, "options": self.options,
            "approve": self.approve, "unapprove": self.unapprove, "preview": self.preview,
            "protect": self.protect, "find_address": self.find_address, "lookup": self.lookup, "update_base": self.update_base,
            "gmail_status": self.gmail_status, "client_file": self.client_file,
            "login": self.login, "logout": self.logout, "test_letter": self.test_letter,
            "trial": self.trial, "unlock": self.unlock, "send": self.send,
            "remind": self.remind, "stop": self.stop, "open": self.open, "mark": self.mark,
            "delete_data": self.delete_data, "quit": self.quit,
        }
        if name not in actions:
            raise AppError("error.bad_value")
        if name != "settings":  # Ustawienia mają własną listę nazw i wartości.
            check_fields(data)
        return actions[name](data)

    def _db(self):
        """Otwiera bazę na czas jednego działania."""
        return store.opened(self.paths)

    # Odczyt

    def state(self, _data):
        """Zwraca wszystko, co pokazuje okno."""
        with self._db() as db:
            context = cases.load_context(db, self.base)
            rows = db.execute("SELECT * FROM companies ORDER BY domain").fetchall()
            language = store.get_setting(db, "letter_language", "auto")
            return {
                "settings": {name: store.get_setting(db, name) for name in SETTINGS},
                "companies": [self._company(context, row, language) for row in rows],
                "protected": [r[0] for r in db.execute("SELECT domain FROM protected ORDER BY 1")],
                "unlocked": sending.is_unlocked(db),
                "budget": sending.budget(db),
                "daily_limit": sending.daily_limit(db),
                "safe_limit": sending.DAILY_LIMIT,
                "max_limit": sending.MAX_DAILY_LIMIT,
                "trial_room": sending.trial_room(db),
                "trials": db.execute(
                    "SELECT COUNT(*) FROM letters WHERE trial = 1 AND draft_id <> ''"
                ).fetchone()[0],
                "test_sent": store.get_setting(db, "test_sent"),
                "lookup_count": len(cases.lookup_candidates(db)),
                "base_date": self.base.date,
                "demo": self.services.demo,
                "data_folder": str(self.paths.root),
            }

    def _company(self, context, row, language):
        """Opisuje jedną firmę: ślady, decyzję, adres, przeszkody i pismo."""
        domain = row["domain"]
        contact = context.contacts.get(domain)
        fields = ("domain", "name", "status", "first_seen", "last_seen", "messages", "subject",
                  "decision", "scope", "brands", "todo", "todo_done", "checked")
        return {
            **{name: row[name] for name in fields},
            "evidence": store.from_json(row["evidence"]),
            "subscription": store.from_json(row["subscription"]),
            "warnings": store.from_json(row["warnings"]),
            "template": letters.choose_template(row),
            "language": letters.choose_language(row, language),
            "risk": cases.risk(context, row),
            "contact": self._contact(contact),
            "approved": cases.approved(contact),
            "obstacle": cases.obstacle(context, row, for_sending=True),
            "single": cases.single_only(context, row),
            "letter": self._letter(context.letters.get(domain)),
            "reminder": self._letter(context.reminders.get(domain)),
            "reminder_ready": cases.reminder_obstacle(context, row) is None,
        }

    @staticmethod
    def _contact(contact):
        """Opisuje adres razem ze źródłem i datą."""
        if contact is None:
            return None
        names = ("channel", "email", "url", "source", "source_date", "quality")
        return {name: contact[name] for name in names}

    @staticmethod
    def _letter(letter):
        """Opisuje stan pisma i termin odpowiedzi."""
        if letter is None:
            return None
        names = ("state", "address", "sent_at", "error", "method", "trial")
        result = {name: letter[name] for name in names}
        if letter["sent_at"]:
            sent = datetime.fromisoformat(letter["sent_at"])
            result["due"] = (sent + cases.DEADLINE).date().isoformat()
            result["overdue"] = cases.is_overdue(letter)
        return result

    def job_state(self, _data):
        """Zwraca postęp zadania w tle."""
        return self.job.state()

    def preview(self, data):
        """Zwraca treść pisma."""
        with self._db() as db:
            return sending.preview(db, self.base, data["domain"], data.get("kind", "first"))

    # Zmiany

    def settings(self, data):
        """Zapisuje ustawienia po sprawdzeniu wartości."""
        with self._db() as db:
            for name, value in data.items():
                if name not in SETTINGS or not isinstance(value, str) or len(value) > 200:
                    raise AppError("error.bad_value")
                value = value.strip()
                if value not in CHOICES.get(name, (value,)):
                    raise AppError("error.bad_value")
                letters.check_line(value)
                if name == "email" and not letters.is_address(value):
                    raise AppError("error.bad_address")
                if name == "daily_limit":
                    value = str(sending.check_number(value, 1, sending.MAX_DAILY_LIMIT))
                store.set_setting(db, name, value)
        return {}

    def decide(self, data):
        """Zapisuje decyzje i zwraca poprzednie, żeby można je było cofnąć."""
        with self._db() as db:
            previous = cases.decide(db, dict(data["changes"]))
        return {"previous": previous}

    def contact(self, data):
        """Zapisuje adres albo formularz podany przez użytkownika."""
        with self._db() as db:
            cases.set_contact(
                db, data["domain"], data["channel"], data.get("email", ""), data.get("url", ""))
        return {}

    def options(self, data):
        """Zapisuje opcje pisma."""
        with self._db() as db:
            cases.set_options(db, data["domain"], **data["options"])
        return {}

    def approve(self, data):
        """Zatwierdza adresy, pojedynczo albo grupą."""
        with self._db() as db:
            done, skipped = cases.approve(
                db, self.base, dict(data["addresses"]), bool(data["batch"]))
        return {"done": done, "skipped": skipped}

    def unapprove(self, data):
        """Cofa zatwierdzenie."""
        with self._db() as db:
            cases.unapprove(db, list(data["domains"]))
        return {}

    def protect(self, data):
        """Dopisuje domenę do listy "nie ruszaj" albo ją usuwa."""
        with self._db() as db:
            cases.protect_domain(db, str(data["domain"]), bool(data["add"]))
        return {}

    def open(self, data):
        """Przygotowuje pismo do ręcznej wysyłki."""
        with self._db() as db:
            return sending.open_manually(
                db, self.paths, self.base, data["domain"], data["how"], data.get("kind", "first"))

    def mark(self, data):
        """Zapisuje, co stało się z pismem. Nie działa w trakcie wysyłki."""
        with sending.exclusive(self.paths), self._db() as db:
            cases.mark(db, self.base, data["domain"], data["what"])
        return {}

    # Import i zadania w tle

    def import_mbox(self, stream, size):
        """Analizuje MBOX prosto ze strumienia. Nie zapisuje kopii pliku."""
        if size > MAX_MBOX:
            raise AppError("error.file_too_big")
        self.job.begin("import", size)

        def action():
            with self._db() as db:
                counted = CountedStream(stream, size, self.job)
                result = importing.import_stream(db, counted, store.get_setting(db, "email"))
                cases.refresh_contacts(db, self.base)
                return result
        self.job.finish(action)
        return self.job.state()

    def find_address(self, data):
        """Szuka adresów w tekście wklejonym przez użytkownika. Nic nie zapisuje ani nie pobiera."""
        found = web.find_addresses(html.escape(data["page"]), data["domain"])
        return {"addresses": [{"email": email, "privacy": privacy} for email, privacy in found[:5]]}

    def lookup(self, _data):
        """Szuka adresów na stronach firm, tylko po włączeniu przez użytkownika."""
        with self._db() as db:
            if store.get_setting(db, "web_lookup") != "1":
                raise AppError("error.lookup_off")
            domains = cases.lookup_candidates(db)

        def action():
            found = 0
            with self._db() as db:
                for domain, result in self.services.look_up_many(
                        domains, stopped=self.job.stopped):
                    self.job.done += 1
                    found += cases.apply_lookup(db, domain, result)
            self.job.report("log.lookup_done", count=found, total=len(domains))
        self.job.start("lookup", action, len(domains))
        return {}

    def update_base(self, _data):
        """Pobiera nową kopię bazy firm."""
        def action():
            count = self.services.update_base(self.paths)
            self.base = companies.load(self.paths)
            with self._db() as db:
                cases.refresh_contacts(db, self.base)
            self.job.report("log.base_updated", count=count)
        self.job.start("base", action)
        return {}

    # Gmail

    def gmail_status(self, _data):
        """Sprawdza, czy jest zapisane logowanie. Magazyn haseł pytamy raz."""
        if self._connected is None:
            saved = self.services.saved_client()
            self._connected = bool(saved)
            self._client = self._client or saved
        return {"connected": self._connected, "client": bool(self._client)}

    def client_file(self, data):
        """Sprawdza credentials.json. Zostaje w pamięci, nie na dysku."""
        self._client = self.services.read_client(str(data["text"]))
        return {}

    def login(self, _data):
        """Otwiera logowanie Google w przeglądarce."""
        if self._client is None:
            raise AppError("error.no_client")

        def action():
            self.services.login(self._client, self.services.open_browser, self.job.stopped)
            self._connected = True
            self.job.report("log.logged_in")
        self.job.start("login", action)
        return {}

    def logout(self, _data):
        """Unieważnia i usuwa token."""
        if self.job.running:
            raise AppError("error.busy")
        revoked = self.services.logout()
        self._connected, self._client = False, None
        return {"revoked": revoked}

    def _gmail_job(self, name, action):
        """Uruchamia zadanie korzystające z Gmaila."""
        def run():
            with self._db() as db:
                return action(sending.Job(
                    db=db, paths=self.paths, base=self.base, connect=self.services.connect,
                    report=self.job.report, wait=self.job.wait, pause=self.pause))
        self.job.start(name, run)
        return {}

    def test_letter(self, _data):
        """Wysyła pismo próbne na adres użytkownika."""
        def action(job):
            sending.send_test(job, store.get_setting(job.db, "language") or texts.system_language())
            store.set_setting(job.db, "test_sent", store.now())
        return self._gmail_job("test", action)

    def trial(self, _data):
        """Tworzy próbne szkice."""
        return self._gmail_job("trial", sending.create_trial)

    def unlock(self, data):
        """Odblokowuje wysyłkę słowem."""
        with self._db() as db:
            sending.unlock(db, str(data["word"]))
        return {}

    def send(self, data):
        """Rozpoczyna wysyłkę."""
        limit = sending.check_number(data.get("limit"), 1, sending.MAX_DAILY_LIMIT)
        return self._gmail_job("send", lambda job: sending.send(job, limit))

    def remind(self, _data):
        """Tworzy szkice ponagleń."""
        return self._gmail_job("remind", sending.create_reminders)

    def stop(self, _data):
        """Przerywa zadanie w tle przed następnym krokiem."""
        self.job.stop()
        return {}

    # Koniec

    def delete_data(self, _data):
        """Usuwa dane programu i token, a potem kończy pracę okna."""
        if self.job.running:
            raise AppError("error.busy")
        with sending.exclusive(self.paths):
            pass  # Drugi proces właśnie wysyła? Wtedy błąd, a nie kasowanie.
        token = "removed"
        try:
            self.services.logout()
        except Exception:
            token = "failed"  # Kłopot z magazynem haseł nie może zatrzymać kasowania plików.
        paths.delete_all(self.paths)
        self.finished = True
        return {"token": token}

    def quit(self, _data):
        """Kończy pracę programu."""
        if self.job.running:
            raise AppError("error.busy")
        self.finished = True
        return {}


class CountedStream:
    """Czyta najwyżej size bajtów i liczy postęp."""

    def __init__(self, stream, size, job):
        self._stream, self._left, self._job = stream, size, job

    def readline(self, limit):
        """Zwraca kawałek linii, jak zwykły plik."""
        if self._job.stopped():
            raise AppError("log.stopped")
        chunk = self._stream.readline(min(limit, self._left)) if self._left else b""
        self._left -= len(chunk)
        self._job.done += len(chunk)
        if not chunk and self._left:
            raise AppError("error.upload_broken")
        return chunk
