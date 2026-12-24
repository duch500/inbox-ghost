"""Zabezpieczenia wysyłki na udawanym Gmailu. Firmy są zmyślone."""

import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core_helpers import ME, NAME, CoreCase, FakeGmail
from inbox_inventory.core import cases, letters, sending, store
from inbox_inventory.core.errors import AppError, GmailRefused
from inbox_inventory.core.lock import exclusive

ROOT = Path(__file__).parent.parent


def days_ago(days):
    return store.stamp(datetime.now(timezone.utc) - timedelta(days=days))


class SendTest(CoreCase):
    """Co wolno wysłać, ile i kiedy."""

    def test_locked_until_trial_and_word(self):
        self.add("a.example")
        gmail = FakeGmail()
        with self.assertRaises(AppError) as error:
            self.send(gmail)
        self.assertEqual(error.exception.code, "error.locked")
        with self.assertRaises(AppError):  # bez próby nie ma odblokowania
            sending.unlock(self.db, "WYSYŁAJ")
        sending.create_trial(self.job(gmail))
        with self.assertRaises(AppError):
            sending.unlock(self.db, "tak")
        self.assertFalse(sending.is_unlocked(self.db))
        sending.unlock(self.db, "WYSYŁAJ")
        self.assertEqual(self.send(gmail), 1)
        self.assertEqual((gmail.created, gmail.recipients()), (1, ["iod@a.example"]))

    def test_trial_has_at_most_15_drafts_and_sends_nothing(self):
        for number in range(20):
            self.add(f"f{number}.example")
        gmail = FakeGmail()
        sending.create_trial(self.job(gmail))
        sending.create_trial(self.job(gmail))
        self.assertEqual((gmail.created, gmail.mail), (15, []))

    def test_daily_limit_counts_all_methods(self):
        for number in range(50):
            self.add(f"f{number}.example")
        self.unlock()
        self.add("dawna.example")
        self.add("reczna.example")
        for domain, days in (("dawna.example", 2), ("reczna.example", 0)):
            row = store.company(self.db, domain)
            store.record_sent(self.db, row, f"iod@{domain}", template="deletion",
                              sent_at=days_ago(days))
        gmail = FakeGmail()
        self.assertEqual(self.send(gmail), 39)
        self.assertEqual(self.send(gmail), 0)
        self.assertEqual(len(gmail.mail), 39)

    def test_user_can_change_daily_limit(self):
        for number in range(12):
            self.add(f"f{number}.example")
        self.unlock()
        store.set_setting(self.db, "daily_limit", "3")
        gmail = FakeGmail()
        self.assertEqual((self.send(gmail), self.send(gmail)), (3, 0))
        store.set_setting(self.db, "daily_limit", "5")
        self.assertEqual(self.send(gmail), 2)
        for broken in ("0", "-1", "999", "x", ""):  # uszkodzony zapis nie znosi limitu
            store.set_setting(self.db, "daily_limit", broken)
            self.assertEqual(sending.daily_limit(self.db), 40)

    def test_run_limit_and_trial_drafts_first(self):
        self.add("z1.example")
        self.add("z2.example")
        gmail = FakeGmail()
        sending.create_trial(self.job(gmail))
        self.add("a.example")
        self.unlock()
        self.assertEqual(self.send(gmail, limit=2), 2)
        self.assertEqual(gmail.recipients(), ["iod@z1.example", "iod@z2.example"])

    def test_pause_between_letters(self):
        for name in "abc":
            self.add(f"{name}.example")
        self.unlock()
        self.send(FakeGmail())
        self.assertEqual(self.waits[0], 0)
        self.assertEqual(len(self.waits), 3)
        self.assertTrue(all(30 <= seconds <= 90 for seconds in self.waits[1:]))

    def test_stop_button(self):
        self.add("a.example")
        self.unlock()
        self.stop = True
        gmail = FakeGmail()
        self.assertEqual(self.send(gmail), 0)
        self.assertEqual(gmail.created, 0)

    def test_change_during_pause_is_respected(self):
        for name in "abc":
            self.add(f"{name}.example")
        self.unlock()
        gmail = FakeGmail()
        job = self.job(gmail)

        def wait(seconds):
            if seconds:  # w czasie przerwy użytkownik zmienia zdanie
                cases.decide(self.db, {"b.example": "keep"})
            return False
        job.wait = wait
        sending.send(job)
        self.assertEqual(gmail.recipients(), ["iod@a.example", "iod@c.example"])

    def test_refusal_stops_and_keeps_draft(self):
        for name in "abc":
            self.add(f"{name}.example")
        self.unlock()
        gmail = FakeGmail(send_errors={2: GmailRefused("error.gmail_refused", status=429)})
        with self.assertRaises(GmailRefused):
            self.send(gmail)
        self.assertEqual([self.state(f"{n}.example") for n in "abc"], ["sent", "draft", None])

    def test_unknown_result_is_never_retried(self):
        for error in (ConnectionError(), AppError("error.gmail_http", status=500)):
            with self.subTest(error=error):
                self.setUp()
                self.add("a.example")
                self.unlock()
                gmail = FakeGmail(send_errors={1: error})
                with self.assertRaises(AppError):
                    self.send(gmail)
                self.assertEqual(self.state("a.example"), "in_progress")
                self.send(gmail)
                self.assertEqual((gmail.mail, gmail.created), ([], 1))

    def test_unknown_result_of_create(self):
        self.add("a.example")
        self.unlock()
        gmail = FakeGmail(create_errors={1: TimeoutError()})
        with self.assertRaises(AppError):
            self.send(gmail)
        self.assertEqual(self.state("a.example"), "in_progress")
        cases.mark(self.db, self.base, "a.example", "undo")
        self.assertEqual(self.send(gmail), 1)

    def test_draft_deleted_in_gmail_is_skipped(self):
        for name in "ab":
            self.add(f"{name}.example")
        gmail = FakeGmail()
        sending.create_trial(self.job(gmail))
        del gmail.drafts["d1"]
        self.unlock()
        self.assertEqual(self.send(gmail, limit=1), 1)  # pominięty nie zjada limitu
        self.send(gmail)
        sending.create_trial(self.job(gmail))
        self.assertEqual((gmail.recipients(), gmail.created), (["iod@b.example"], 2))
        self.assertEqual(self.state("a.example"), "draft_deleted")
        cases.mark(self.db, self.base, "a.example", "undo")  # decyzja użytkownika
        self.assertEqual(self.send(gmail), 1)

    def test_draft_edited_in_gmail_is_sent_as_edited(self):
        self.add("a.example")
        gmail = FakeGmail()
        sending.create_trial(self.job(gmail))
        edited = letters.build_message((ME, NAME), "iod@a.example", "Poprawiony", "Treść\n")
        gmail.drafts["d1"] = edited
        self.unlock()
        self.send(gmail)
        self.assertEqual(gmail.mail, [edited])

    def test_changes_after_draft_block_it(self):
        changes = {
            "adres": lambda: cases.set_contact(self.db, "a.example", "email", "x@a.example"),
            "szablon": lambda: cases.set_options(self.db, "a.example", template="intermediary"),
            "decyzja": lambda: cases.decide(self.db, {"a.example": "limit"}),
            "zostaw": lambda: cases.decide(self.db, {"a.example": "keep"}),
            "zatwierdzenie": lambda: cases.unapprove(self.db, ["a.example"]),
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.setUp()
                self.add("a.example")
                gmail = FakeGmail()
                sending.create_trial(self.job(gmail))
                change()
                self.unlock()
                self.assertEqual(self.send(gmail), 0)
                self.assertEqual((gmail.mail, gmail.created), ([], 1))

    def test_other_account_and_messages_without_personal_data(self):
        self.add("a.example")
        self.unlock()
        errors = []
        for gmail in (
            FakeGmail(address="ktos.inny@example.org"),
            FakeGmail(create_errors={1: ConnectionError(f"{ME} {NAME}")}),
        ):
            with self.assertRaises(AppError) as error:
                self.send(gmail)
            self.assertEqual(gmail.mail, [])
            errors.append(f"{error.exception.code} {error.exception.params}")
        shown = " ".join(errors) + str(self.log) + store.letter(self.db, "a.example")["error"]
        for secret in (ME, NAME, "ktos.inny@example.org"):
            self.assertNotIn(secret, shown)

    def test_second_process_is_refused(self):
        self.add("a.example")
        self.unlock()
        code = (
            "import sys, pathlib\n"
            "from inbox_inventory.core.paths import Paths\n"
            "from inbox_inventory.core.lock import exclusive\n"
            "with exclusive(Paths(pathlib.Path(sys.argv[1]))):\n"
            "    print('mam', flush=True); sys.stdin.read()\n"
        )
        other = subprocess.Popen(
            [sys.executable, "-c", code, str(self.paths.root)], cwd=ROOT, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={**os.environ, "PYTHONPATH": str(ROOT)},
        )
        gmail = FakeGmail()
        try:
            self.assertEqual(other.stdout.readline().strip(), "mam")
            for action in (
                lambda: self.send(gmail),
                lambda: sending.create_trial(self.job(gmail)),
                lambda: sending.create_reminders(self.job(gmail)),
                lambda: sending.open_manually(self.db, self.paths, self.base, "a.example", "copy"),
            ):
                with self.assertRaises(AppError) as error:
                    action()
                self.assertEqual(error.exception.code, "error.busy")
        finally:
            other.kill()
            other.communicate()
        self.assertEqual(self.send(gmail), 1)

    def test_lock_is_released_after_error(self):
        with self.assertRaises(RuntimeError), exclusive(self.paths):
            raise RuntimeError
        with exclusive(self.paths):
            pass

    def test_test_letter_goes_only_to_me(self):
        self.add("a.example")
        gmail = FakeGmail()
        sending.send_test(self.job(gmail))
        message = gmail.mail[0]
        self.assertEqual((message["To"], message["Cc"], message["Bcc"]), (ME, None, None))
        self.assertTrue(message["Subject"].startswith("TEST: "))
        self.assertTrue(message.get_content().startswith("TEST."))
        self.assertIsNone(self.state("a.example"))
        self.assertFalse(sending.is_unlocked(self.db))
        with self.assertRaises(AppError):
            sending.send_test(self.job(FakeGmail(address="inny@example.org")))

    def test_identity_is_required(self):
        self.add("a.example")
        self.unlock()
        store.set_setting(self.db, "full_name", " ")
        with self.assertRaises(AppError):
            self.send(FakeGmail())


class AuditSendTest(CoreCase):
    """Każdy test odpowiada błędowi znalezionemu w audycie."""

    def test_draft_sent_by_hand_blocks_second_letter(self):
        self.add("a.example", email="iod@grupa.example")
        gmail = FakeGmail()
        sending.create_trial(self.job(gmail))
        self.add("b.example", email="iod@grupa.example")
        gmail.drafts.clear()  # użytkownik wysłał szkic sam, w Gmailu
        self.unlock()
        self.assertEqual((self.send(gmail), self.send(gmail)), (0, 0))
        self.assertEqual((gmail.created, self.obstacle("b.example")), (1, "already_written"))
        cases.mark(self.db, self.base, "a.example", "sent")
        self.assertEqual(self.state("a.example"), "sent")

    def after(self, method, change):
        """Udawany Gmail, który w trakcie wywołania metody zmienia dane."""
        gmail = FakeGmail()
        original = getattr(gmail, method)

        def changed(*args):
            result = original(*args)
            change()
            return result
        setattr(gmail, method, changed)
        return gmail

    def test_change_during_network_calls_stops_letter(self):
        changes = {
            "zostaw": lambda: cases.decide(self.db, {"a.example": "keep"}),
            "nie ruszaj": lambda: cases.protect_domain(self.db, "a.example"),
            "cofnięte": lambda: cases.unapprove(self.db, ["a.example"]),
            "adres": lambda: cases.set_contact(self.db, "a.example", "email", "nowy@a.example"),
            "blokada": lambda: store.set_setting(self.db, sending.UNLOCKED, ""),
        }
        for name, change in changes.items():
            for method in ("ready", "create_draft"):
                with self.subTest(name=name, method=method):
                    self.setUp()
                    self.add("a.example")
                    self.unlock()
                    gmail = self.after(method, change)
                    self.assertEqual((self.send(gmail), gmail.mail), (0, []))

    def test_reminder_respects_change_during_run(self):
        self.add("a.example")
        row = store.company(self.db, "a.example")
        store.record_sent(self.db, row, "iod@a.example", template="deletion", sent_at=days_ago(40))
        gmail = self.after("ready", lambda: cases.decide(self.db, {"a.example": "keep"}))
        self.assertEqual(sending.create_reminders(self.job(gmail)), 0)
        self.assertEqual(gmail.created, 0)

    def test_reopening_checks_everything_again(self):
        changes = {
            "protected": lambda: cases.protect_domain(self.db, "a.example"),
            "not_approved": lambda: cases.unapprove(self.db, ["a.example"]),
            "no_decision": lambda: cases.decide(self.db, {"a.example": "junk"}),
        }
        for code, change in changes.items():
            with self.subTest(code):
                self.setUp()
                self.add("a.example")
                sending.open_manually(self.db, self.paths, self.base, "a.example", "gmail")
                change()
                with self.assertRaises(AppError) as error:
                    sending.open_manually(self.db, self.paths, self.base, "a.example", "gmail")
                self.assertEqual(error.exception.code, f"obstacle.{code}")

    def test_draft_with_old_text_is_not_sent(self):
        changes = {
            "zakres": lambda: cases.set_options(self.db, "a.example", scope="Tylko rekrutacja."),
            "język": lambda: cases.set_options(self.db, "a.example", language="pl"),
            "podpis": lambda: store.set_setting(self.db, "full_name", "Inne Nazwisko"),
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.setUp()
                self.add("a.example")
                gmail = FakeGmail()
                sending.create_trial(self.job(gmail))
                change()
                self.unlock()
                self.assertEqual((self.send(gmail), gmail.mail), (0, []))
                self.assertEqual(self.obstacle("a.example", True), "draft_outdated")

    def test_limit_counts_opened_letters(self):
        for number in range(41):
            self.add(f"f{number}.example")
        for number in range(40):
            sending.open_manually(self.db, self.paths, self.base, f"f{number}.example", "copy")
        self.assertEqual(sending.budget(self.db), 0)
        with self.assertRaises(AppError):
            sending.open_manually(self.db, self.paths, self.base, "f40.example", "copy")
        cases.mark(self.db, self.base, "f0.example", "undo")
        self.assertEqual(sending.budget(self.db), 1)


class ReminderTest(CoreCase):
    """Ponaglenia powstają tylko jako szkice i tylko raz."""

    def add_sent(self, domain, days, **fields):
        self.add(domain, **fields)
        row = store.company(self.db, domain)
        store.record_sent(self.db, row, f"iod@{domain}", template="deletion", sent_at=days_ago(days))

    def test_only_overdue_once_and_not_sent(self):
        self.add_sent("dawna.example", 40)
        self.add_sent("nowa.example", 5)
        self.add_sent("chroniona.example", 40)
        self.add_sent("zmieniona.example", 40)
        cases.decide(self.db, {"chroniona.example": "keep", "zmieniona.example": "junk"})
        gmail = FakeGmail()
        self.assertEqual(sending.create_reminders(self.job(gmail)), 1)
        self.assertEqual(sending.create_reminders(self.job(gmail)), 0)
        self.assertEqual([m["To"] for m in gmail.drafts.values()], ["iod@dawna.example"])
        self.assertTrue(gmail.drafts["d1"]["Subject"].startswith("Reminder: Request for erasure"))
        self.assertEqual(gmail.mail, [])
        self.assertEqual(self.state("dawna.example"), "sent")

    def test_answered_case_gets_no_reminder(self):
        self.add_sent("a.example", 40)
        cases.mark(self.db, self.base, "a.example", "replied")
        self.assertEqual(sending.reminders(self.db, self.base), [])

    def test_unknown_result_of_reminder_waits_for_user(self):
        self.add_sent("a.example", 40)
        with self.assertRaises(AppError):
            sending.create_reminders(self.job(FakeGmail(create_errors={1: TimeoutError()})))
        self.assertEqual(self.state("a.example", "reminder"), "in_progress")
        self.assertEqual(sending.reminders(self.db, self.base), [])
        cases.mark(self.db, self.base, "a.example", "reminder_undo")
        self.assertEqual(len(sending.reminders(self.db, self.base)), 1)


class ManualTest(CoreCase):
    """Opcja bez konfiguracji: te same blokady, limit i historia."""

    def open(self, domain="a.example", how="gmail"):
        return sending.open_manually(self.db, self.paths, self.base, domain, how)

    def test_opened_letter_blocks_automatic_sending(self):
        self.add("a.example")
        opened = self.open()
        self.assertTrue(opened["link"].startswith("https://mail.google.com/mail/?view=cm&"))
        self.unlock()
        gmail = FakeGmail()
        self.assertEqual(self.send(gmail), 0)
        cases.mark(self.db, self.base, "a.example", "sent")
        self.assertEqual((self.send(gmail), self.state("a.example")), (0, "sent"))
        self.assertEqual(store.sent_last_day(self.db), 1)

    def test_not_sent_returns_to_queue(self):
        self.add("a.example")
        self.open()
        self.open()  # ponowne otwarcie jest dozwolone
        cases.mark(self.db, self.base, "a.example", "undo")
        self.unlock()
        self.assertEqual(self.send(FakeGmail()), 1)

    def test_same_obstacles_as_automatic(self):
        self.add("a.example", approve=False)
        self.add("b.example", decision="keep")
        for domain, code in (("a.example", "not_approved"), ("b.example", "protected")):
            with self.assertRaises(AppError) as error:
                self.open(domain)
            self.assertEqual(error.exception.code, f"obstacle.{code}")

    def test_daily_limit(self):
        self.add("a.example")
        row = store.company(self.db, "a.example")
        for _ in range(40):
            self.db.execute("INSERT INTO send_log VALUES (?, 'x', 'x', '', 'first')", (store.now(),))
        with self.assertRaises(AppError) as error:
            self.open()
        self.assertEqual(error.exception.code, "log.daily_limit")
        self.assertIsNotNone(row)

    def test_long_letter_is_copied_not_cut(self):
        self.add("a.example", language="pl")
        self.assertEqual(self.open(how="mailto")["link"], "")
        self.assertIn("Z poważaniem", self.open(how="mailto")["body"])

    def test_draft_from_gmail_cannot_be_opened_manually(self):
        self.add("a.example")
        sending.create_trial(self.job(FakeGmail()))
        with self.assertRaises(AppError):
            self.open()


if __name__ == "__main__":
    unittest.main()
