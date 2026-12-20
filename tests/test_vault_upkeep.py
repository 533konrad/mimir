"""Behaviour of skills/mimir/scripts/vault_upkeep.py, the two-weekly upkeep.

It runs while nobody is watching, so these pin what must hold without a human
in the loop: a human's note is never lost or rewritten, nothing is archived
without two weeks' notice, a broken digest stops everything, and `undo` gives
back the vault byte for byte.

Run: python3 -m unittest discover -s tests -v
"""
import datetime as dt
import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

from test_vault_lint import (  # noqa: E402  (same folder, run via discover)
    SCRIPTS, SOURCES, TODAY, _load, _VaultCase, bv, note, reference_digest, vl, write,
)

sys.path.insert(0, str(SCRIPTS))
vu = _load("vault_upkeep")

DAY = dt.timedelta(days=1)
OLD = {"created": "2026-01-05", "updated": "2026-01-05"}


class _UpkeepCase(_VaultCase):
    def setUp(self):
        super().setUp()
        self.build()

    def put(self, rel, text, touched=dt.date(2026, 1, 5)):
        """A note whose file is as old as its frontmatter says."""
        p = write(self.vault, rel, text)
        stamp = dt.datetime.combine(touched, dt.time(12)).timestamp()
        os.utime(p, (stamp, stamp))
        return p

    def run_cmd(self, *args, today=TODAY):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = vu.main([args[0], "--vault", str(self.vault), "--today", today.isoformat(), *args[1:]])
        return code, out.getvalue()

    def upkeep(self, today=TODAY, *finish_args):
        self.assertEqual(self.run_cmd("begin", today=today)[0], 0)
        code, out = self.run_cmd("finish", *finish_args, today=today)
        self.assertEqual(code, 0, out)
        return out

    def files(self):
        """Every file a human sees, as bytes."""
        return {p.relative_to(self.vault).as_posix(): p.read_bytes()
                for p in self.vault.rglob("*")
                if p.is_file() and not {".mimir", ".git"} & set(p.relative_to(self.vault).parts)}

    def exists(self, rel):
        return (self.vault / rel).is_file()


class ScheduleTest(_UpkeepCase):
    def test_weekly_schedule_runs_every_two_weeks(self):
        ran = []
        for week in range(5):
            day = TODAY + 7 * week * DAY
            if self.run_cmd("begin", "--scheduled", today=day)[0] == 0:
                self.run_cmd("finish", today=day)
                ran.append(week)
        self.assertEqual(ran, [0, 2, 4])

    def test_a_late_run_does_not_skip_a_slot(self):
        self.upkeep(today=TODAY + 2 * DAY)  # the laptop was off until Wednesday
        self.assertEqual(self.run_cmd("begin", "--scheduled", today=TODAY + 14 * DAY)[0], 0)

    def test_too_early_changes_nothing(self):
        self.upkeep()
        before = self.files()
        code, out = self.run_cmd("begin", "--scheduled", today=TODAY + 7 * DAY)
        self.assertEqual(code, 3)
        self.assertIn("Jeszcze nie pora", out)
        self.assertEqual(self.files(), before)

    def test_the_command_works_any_day(self):
        self.upkeep()
        self.assertEqual(self.run_cmd("begin", today=TODAY + DAY)[0], 0)

    def test_finish_needs_begin(self):
        self.assertEqual(self.run_cmd("finish")[0], 2)

    def test_only_three_restore_points_are_kept(self):
        for _ in range(5):
            self.assertEqual(self.run_cmd("begin")[0], 0)
        runs = [p for p in (self.vault / ".mimir/upkeep").iterdir() if p.is_dir()]
        self.assertEqual(len(runs), 3)


class ArchiveTest(_UpkeepCase):
    def test_status_archive_moves_at_once_and_keeps_the_text(self):
        p = self.put("work/stary-klient.md", note("Stary klient", "Skończone.", status="archive", **OLD))
        original = p.read_bytes()
        self.upkeep()
        self.assertFalse(self.exists("work/stary-klient.md"))
        self.assertEqual((self.vault / "archive/work/stary-klient.md").read_bytes(), original)

    def test_expired_note_is_announced_first_and_moved_two_weeks_later(self):
        self.put("work/zlecenia/oferta-wiosna.md", note("Oferta wiosna", "Wysłana.", **OLD))
        self.assertIn("Pójdą do archiwum następnym razem", self.upkeep())
        self.assertTrue(self.exists("work/zlecenia/oferta-wiosna.md"))
        self.assertIn("[[oferta-wiosna]]", (self.vault / "moc/porzadki.md").read_text(encoding="utf-8"))

        self.upkeep(today=TODAY + DAY)  # run by hand the next day: still too soon
        self.assertTrue(self.exists("work/zlecenia/oferta-wiosna.md"))

        self.upkeep(today=TODAY + 14 * DAY)
        moved = self.vault / "archive/work/zlecenia/oferta-wiosna.md"
        self.assertTrue(moved.is_file())
        self.assertEqual(moved.read_text(encoding="utf-8"),
                         note("Oferta wiosna", "Wysłana.", **dict(OLD, status="archive")))
        self.assertIn("[[oferta-wiosna]]", (self.vault / "moc/dziennik-zmian.md").read_text(encoding="utf-8"))

    def test_an_edit_after_the_announcement_saves_the_note(self):
        p = self.put("work/pomysl.md", note("Pomysł", "Stary.", **OLD))
        self.upkeep()
        self.put("work/pomysl.md", p.read_text(encoding="utf-8") + "\nJednak żyje.\n")
        self.upkeep(today=TODAY + 14 * DAY)
        self.assertTrue(self.exists("work/pomysl.md"))

    def test_what_never_moves_on_age(self):
        keep = {
            "people/m-k.md": note("M. K.", "Znajoma.", **OLD),
            "self/nawyk.md": note("Nawyk", "Codziennie.", **OLD),
            "work/zasady.md": note("Zasady", "Stałe.", **dict(OLD, horizon="evergreen")),
            "work/plan-roku.md": note("Plan roku", "Cele.", **dict(OLD, horizon="year")),
            "play/kiedys.md": note("Kiedyś", "Może.", **dict(OLD, status="someday")),
            "work/bez-dat.md": "---\ntitle: Bez dat\nstatus: active\nhorizon: now\n---\n\nTekst.\n",
            "work/bez-frontmattera.md": "Luźny tekst.\n",
            "library/zrodla/artykul.md": note("Artykuł", "Źródło.", **OLD),
            "work/w-uzyciu.md": note("W użyciu", "Wzór.", **OLD),
        }
        for rel, text in keep.items():
            self.put(rel, text)
        self.put("work/zywa.md", note("Żywa", "Korzystam z [[w-uzyciu]]."), touched=TODAY)
        for i in range(3):
            self.upkeep(today=TODAY + 14 * i * DAY)
        for rel in keep:
            self.assertTrue(self.exists(rel), rel)

    def test_an_edit_without_a_new_date_still_counts_as_life(self):
        self.put("work/edytowana.md", note("Edytowana", "Dziś dopisane.", **OLD), touched=TODAY)
        self.assertEqual(vu.find_moves(self.vault, {}, TODAY, "pl")["announce"], {})

    def test_dead_notes_linking_each_other_go_together(self):
        self.put("work/a1.md", note("A1", "Zobacz [[a2]].", **OLD))
        self.put("work/a2.md", note("A2", "Zobacz [[a1]].", **OLD))
        self.assertEqual(set(vu.find_moves(self.vault, {}, TODAY, "pl")["announce"]),
                         {"work/a1.md", "work/a2.md"})

    def test_a_move_that_would_break_a_link_is_left_to_the_human(self):
        self.put("work/a.md", note("A", "x", **dict(OLD, status="archive")))
        self.put("work/b.md", note("B", "![szkic](../attachments/szkic.png)", **dict(OLD, status="archive")))
        self.put("work/c.md", note("C", "x", **dict(OLD, status="archive")))
        self.put("work/d.md", note("D", "[www](https://example.com/work/d) i [[c]]", **dict(OLD, status="archive")))
        self.put("play/linkuje.md", note("Linkuje", "[[work/a|A]]"), touched=TODAY)
        out = self.upkeep()
        self.assertIn("Do przeniesienia ręcznie", out)
        for rel, stays in (("work/a.md", True), ("work/b.md", True), ("work/c.md", False), ("work/d.md", False)):
            self.assertEqual(self.exists(rel), stays, rel)

    def test_archive_is_never_overwritten(self):
        self.put("archive/work/raport.md", note("Raport", "Stary raport.", status="archive"))
        self.put("work/raport.md", note("Raport", "Nowy raport.", status="archive"))
        self.upkeep()
        self.assertIn("Nowy", (self.vault / "work/raport.md").read_text(encoding="utf-8"))
        self.assertIn("Stary", (self.vault / "archive/work/raport.md").read_text(encoding="utf-8"))

    def test_links_and_maps_survive_the_move(self):
        self.put("work/zlecenia/okladka-wydawnictwo.md",
                 note("Okładka", "Gotowe.", status="archive", moc='"[[home]]"', **OLD))
        self.upkeep()
        report = self.lint()
        self.assertEqual(report["broken_links"], [])
        self.assertEqual(report["one_sided_moc"], [])

    def test_windows_line_endings_survive(self):
        data = note("CRLF", "Tekst.", status="active").replace("\n", "\r\n").encode()
        self.assertEqual(vu.with_status_archive(data), data.replace(b"status: active", b"status: archive"))

    def test_plan_writes_nothing(self):
        self.put("work/stary.md", note("Stary", "x", status="archive"))
        before = self.files()
        code, out = self.run_cmd("plan")
        self.assertEqual(code, 0)
        self.assertIn("[[stary]]", out)
        self.assertEqual(self.files(), before)


class DigestAndInboxTest(_UpkeepCase):
    def setUp(self):
        super().setUp()
        for rel, text in SOURCES.items():
            write(self.vault, rel, text)

    def test_a_full_run(self):
        write(self.vault, "inbox/pomysl-na-kurs.md", "Kurs akwareli online?\n")
        self.run_cmd("begin")
        reference_digest(self.vault)
        code, out = self.run_cmd("finish", "--move", "inbox/pomysl-na-kurs.md=work")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.vault / "work/pomysl-na-kurs.md").read_text(encoding="utf-8"),
                         "Kurs akwareli online?\n")
        log = (self.vault / "moc/dziennik-zmian.md").read_text(encoding="utf-8")
        self.assertIn("odświeżone: [[podcast-wycena]]", log)
        self.assertIn("porządki: z inboxa: [[pomysl-na-kurs]]", log)
        self.assertEqual(self.lint()["broken_links"], [])

    def test_a_broken_digest_stops_the_archive(self):
        self.put("work/stary.md", note("Stary", "x", status="archive"))
        self.run_cmd("begin")
        reference_digest(self.vault)
        p = self.vault / "self/wloski.md"
        good = p.read_text(encoding="utf-8")
        p.write_text(good.replace("A2 do wiosny.", "B1."), encoding="utf-8")
        code, out = self.run_cmd("finish")
        self.assertEqual(code, 1)
        self.assertIn("self/wloski.md", out)
        self.assertTrue(self.exists("work/stary.md"))
        self.assertFalse(self.exists("moc/porzadki.md"))

        p.write_text(good, encoding="utf-8")  # the assistant repairs it and tries again
        self.assertEqual(self.run_cmd("finish")[0], 0)
        self.assertTrue(self.exists("archive/work/stary.md"))

    def test_rewriting_an_inbox_note_is_caught_but_frontmatter_is_fine(self):
        p = write(self.vault, "inbox/mysl.md", "Moja myśl.\n")
        self.run_cmd("begin")
        p.write_text("Ładniejsza myśl.\n", encoding="utf-8")
        self.assertEqual(self.run_cmd("finish", "--move", "inbox/mysl.md=work")[0], 1)
        p.write_text(note("Myśl", "").split("# Myśl")[0] + "Moja myśl.\n", encoding="utf-8")
        code, out = self.run_cmd("finish", "--move", "inbox/mysl.md=work")
        self.assertEqual(code, 0, out)

    def test_bad_inbox_moves_are_refused(self):
        write(self.vault, "inbox/okladka-wydawnictwo.md", "x\n")
        for bad in ("inbox/nie-ma.md=work", "self/wloski.md=work", "inbox/podcast-wycena.md=archive",
                    "inbox/podcast-wycena.md=../poza", "inbox/../self/wloski.md=work",
                    "inbox/podcast-wycena.md=people/rodzina", "inbox/podcast-wycena.md=library/zrodla",
                    "inbox/okladka-wydawnictwo.md=work/zlecenia", "inbox/podcast-wycena.md"):
            with self.subTest(bad):
                self.run_cmd("begin")
                before = self.files()
                self.assertEqual(self.run_cmd("finish", "--move", bad)[0], 1)
                self.assertEqual(self.files(), before)


class UndoTest(_UpkeepCase):
    def full_run(self):
        for rel, text in SOURCES.items():
            write(self.vault, rel, text)
        (self.vault / "inbox/skan.pdf").write_bytes(b"%PDF-1.4\x00\xff")
        (self.vault / "work/crlf.md").write_bytes(
            note("CRLF", "Zażółć.", status="archive").replace("\n", "\r\n").encode("utf-8"))
        before = self.files()
        self.run_cmd("begin")
        reference_digest(self.vault)
        (self.vault / "inbox/skan.pdf").rename(self.vault / "library/zrodla/skan.pdf")
        log = self.vault / "moc/dziennik-zmian.md"
        log.write_text(log.read_text(encoding="utf-8") + "- [2026-11-11] odświeżone: [[skan.pdf]]\n", encoding="utf-8")
        return before

    def test_undo_restores_every_byte(self):
        before = self.full_run()
        code, out = self.run_cmd("finish")
        self.assertEqual(code, 0, out)
        self.assertNotEqual(self.files(), before)
        self.assertEqual(self.run_cmd("undo")[0], 0)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.run_cmd("undo")[0], 2, "nothing left to undo")

    def test_undo_works_on_a_run_that_never_finished(self):
        before = self.full_run()
        self.assertEqual(self.run_cmd("undo")[0], 0)
        self.assertEqual(self.files(), before)

    def test_a_change_log_the_assistant_forgot_to_sign_is_undone_too(self):
        before = self.full_run()
        log = self.vault / "moc/dziennik-zmian.md"
        log.write_text(log.read_text(encoding="utf-8").replace("author: assistant\n", ""), encoding="utf-8")
        self.assertEqual(self.run_cmd("finish")[0], 0)
        self.run_cmd("undo")
        self.assertEqual(self.files(), before)

    def test_undoing_an_unfinished_run_keeps_the_notice(self):
        self.put("work/oferta-wiosna.md", note("Oferta wiosna", "x", **OLD))
        self.upkeep()
        self.run_cmd("begin", today=TODAY + 14 * DAY)
        self.run_cmd("undo", today=TODAY + 14 * DAY)
        self.upkeep(today=TODAY + 14 * DAY)
        self.assertTrue(self.exists("archive/work/oferta-wiosna.md"))

    def test_undo_keeps_what_the_human_did_afterwards(self):
        self.full_run()
        self.run_cmd("finish")
        mine = self.vault / "self/wloski.md"
        mine.write_text(mine.read_text(encoding="utf-8") + "\nMoje po porządkach.\n", encoding="utf-8")
        write(self.vault, "inbox/nowa-mysl.md", "Nowa myśl.\n")
        code, out = self.run_cmd("undo")
        self.assertEqual(code, 0)
        self.assertIn("self/wloski.md", out)
        self.assertIn("Moje po porządkach.", mine.read_text(encoding="utf-8"))
        self.assertTrue(self.exists("inbox/nowa-mysl.md"))

    def test_replaced_versions_are_kept(self):
        self.full_run()
        self.run_cmd("finish")
        self.run_cmd("undo")
        kept = {p.name for p in (self.vault / ".mimir/upkeep").rglob("undone/**/*") if p.is_file()}
        self.assertIn("wycena-ilustracji.md", kept)


class GitTest(_UpkeepCase):
    def git(self, *args, cwd=None):
        r = subprocess.run(["git", *args], cwd=cwd or self.vault, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout)
        return r.stdout.strip()

    def init(self, where):
        self.git("init", "-q", "-b", "main", cwd=where)
        for k, v in (("user.name", "Ola"), ("user.email", "ola@example.com"), ("commit.gpgsign", "false")):
            self.git("config", k, v, cwd=where)

    def test_each_run_is_a_commit_and_reaches_the_remote(self):
        self.init(self.vault)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "start")
        self.git("init", "-q", "--bare", "-b", "main", str(self.tmp / "github.git"), cwd=self.tmp)
        self.git("remote", "add", "origin", str(self.tmp / "github.git"))
        self.git("push", "-q", "-u", "origin", "main")
        write(self.vault, "work/stary.md", note("Stary", "x", status="archive"))
        self.assertIn("wysłane na GitHub", self.upkeep())
        self.run_cmd("undo")
        log = self.git("log", "--format=%s", "origin/main").splitlines()
        self.assertEqual(log, [f"Mimir: cofnięte porządki z {TODAY}", f"Mimir: porządki {TODAY}",
                               f"Mimir: przed porządkami {TODAY}", "start"])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertNotIn("before.zip", self.git("ls-files"))

    def test_no_remote_means_local_commits_only(self):
        self.init(self.vault)
        self.assertIn("Zapisane w gicie.", self.upkeep())

    def test_a_vault_inside_another_repo_is_not_committed(self):
        self.init(self.tmp)
        out = self.upkeep()
        self.assertNotIn("gicie", out)
        self.assertEqual(self.git("status", "--porcelain", cwd=self.tmp).splitlines()[0][:2], "??")

    def test_no_git_is_fine(self):
        self.assertNotIn("git", self.upkeep().lower())


class ShippedWithTheVaultTest(_UpkeepCase):
    def test_persona_and_script_travel_together(self):
        for lang, phrases in {
            "pl": ("zrób porządki", "begin", "--scheduled", "finish", "--move", "undo", "moc/porzadki.md"),
            "en": ("tidy up", "begin", "--scheduled", "finish", "--move", "undo", "moc/upkeep.md"),
        }.items():
            section = "\n".join(bv.UPKEEP[lang])
            for phrase in phrases:
                self.assertIn(phrase, section)
            self.assertIn(vu.TEXT[lang]["page"], section)
            self.assertIn(vu.TEXT[lang]["log"], "\n".join(bv.DIGEST[lang]))
        self.assertEqual(set(vu.TEXT["pl"]), set(vu.TEXT["en"]))
        persona = (self.vault / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn(bv.UPKEEP_HEADING["pl"], persona)

    def test_the_copy_inside_the_vault_finds_its_vault(self):
        script = self.vault / ".mimir/vault_upkeep.py"
        for cmd in ("begin", "finish"):
            r = subprocess.run([sys.executable, str(script), cmd], cwd=self.tmp, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, encoding="utf-8",
                               env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(self.exists("moc/porzadki.md"))
        self.assertFalse((self.vault / ".mimir/__pycache__").exists())

    def test_english_vault(self):
        self.build(language="en", vault_path=str(self.tmp / "brain"))
        self.vault = self.tmp / "brain"
        self.put("work/old.md", note("Old", "x", status="archive"))
        self.assertIn("Moved to the archive", self.upkeep())
        self.assertTrue(self.exists("moc/upkeep.md"))
        self.assertTrue(self.exists("moc/change-log.md"))

    def test_an_older_vault_gains_the_upkeep_and_loses_nothing(self):
        for name in ("CLAUDE.md", "AGENTS.md"):
            p = self.vault / name
            p.write_text(p.read_text(encoding="utf-8").split("\n## Odśwież wiedzę")[0] + "\nMoja zasada.\n",
                         encoding="utf-8")
        (self.vault / ".mimir/vault_upkeep.py").unlink()
        before = self.files()
        changed = bv.add_upkeep(self.vault)
        self.assertEqual(set(changed), {".mimir/vault_upkeep.py", "CLAUDE.md", "AGENTS.md"})
        after = self.files()
        for rel, old in before.items():
            self.assertTrue(after[rel].startswith(old), rel)
        persona = after["CLAUDE.md"].decode("utf-8")
        self.assertEqual(persona.count(bv.UPKEEP_HEADING["pl"]), 1)
        self.assertEqual(persona.count("## Odśwież wiedzę"), 1)
        self.assertEqual(bv.add_upkeep(self.vault), [], "a second time changes nothing")

    def test_add_upkeep_needs_a_vault_with_an_assistant(self):
        with self.assertRaises(bv.BuildError):
            bv.add_upkeep(self.tmp)
        (self.vault / "CLAUDE.md").unlink()
        (self.vault / "AGENTS.md").unlink()
        with self.assertRaises(bv.BuildError):
            bv.add_upkeep(self.vault)


if __name__ == "__main__":
    unittest.main()
