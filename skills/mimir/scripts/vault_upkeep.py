#!/usr/bin/env python3
"""Keep a Mimir vault tidy on its own, every two weeks.

The assistant does the part that needs a model (working sources from `inbox/`
into `library/`). This script does everything that needs to be predictable:
when a run is due, a restore point before anything changes, the check that the
human's notes were left alone, moving finished notes to `archive/`, the report,
the git commit, and putting it all back with `undo`.

    python3 vault_upkeep.py begin [--scheduled]   # restore point; exit 3 = not due yet
    ... the assistant digests the inbox ...
    python3 vault_upkeep.py finish [--move "inbox/a.md=work/projects"]
    python3 vault_upkeep.py undo                  # put the last run back
    python3 vault_upkeep.py plan                  # what would be archived; writes nothing

What moves to `archive/`, and what never does:

* A note with `status: archive` sitting outside `archive/` moves at once. A
  human already decided.
* An `active` note moves on age only when all of this holds: its horizon has
  run out (`now` after 45 days, `quarter` after 120), it lives in work/,
  public/, play/ or library/, and no living note links to it. It is announced
  first and moves on the NEXT run, so there are about two weeks to object.
  Any edit in between takes it off the list.
* `people/`, `self/`, `year`, `someday` and `evergreen` never move on age.
* Nothing is deleted and nothing is overwritten. A move that would break a link
  written with a folder path is left for the human and reported.

"Age" is the newest of `updated:`, `created:` and the file's own modification
time. People edit notes without touching `updated:`, so each of these can only
make a note look younger than it is, and a mistake keeps a note in place.

Cron cannot say "every two weeks". Schedule it weekly with `--scheduled`: a run
that comes too early exits with code 3 and changes nothing.

Stdlib only, Python 3.8+. Exit codes: 0 done, 1 the digest broke a rule (nothing
was archived), 2 cannot run, 3 not due yet.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from urllib.parse import unquote

sys.dont_write_bytecode = True  # no __pycache__ inside the user's vault
sys.path.insert(0, str(Path(__file__).resolve().parent))
import vault_lint as vl  # noqa: E402  (its neighbour, here and in .mimir/)

EVERY_DAYS = 14
# A run that came two days late must not push the next weekly slot to day 19.
DUE_AFTER = EVERY_DAYS - 2
EXPIRES = {"now": 45, "quarter": 120}
AGE_BLOCKS = ("work", "public", "play", "library")
STATE = ".mimir/upkeep.json"
RUNS = ".mimir/upkeep"
KEEP_RUNS = 3

TEXT = {
    "pl": {
        "page": "moc/porzadki.md", "log": "moc/dziennik-zmian.md",
        "page_title": "Porządki", "log_title": "Dziennik zmian", "tag": "porzadki",
        "not_due": "Jeszcze nie pora. Ostatnie porządki: {last}, następne od {next}.",
        "ready": "Punkt powrotu zapisany. W inboxie czeka: {n}.",
        "unfinished": "Poprzednie porządki ({run}) nie doszły do końca. Zaczynam od nowa, niczego nie cofam.",
        "no_begin": "Najpierw `begin`.",
        "broken": "Nic nie przeniesiono do archiwum. Złamane zasady:",
        "done": "Porządki skończone.",
        "last_next": "Ostatnie: {last}. Następne: od {next}.",
        "archived": "Przeniesione do archiwum", "sorted": "Rozłożone z inboxa",
        "announced": "Pójdą do archiwum następnym razem",
        "announced_how": "Chcesz którąś zachować? Popraw w niej cokolwiek albo ustaw `horizon: evergreen`.",
        "by_hand": "Do przeniesienia ręcznie",
        "by_hand_how": "Przeciągnij w Obsidianie, wtedy linki poprawią się same.",
        "untouched": "bez zmian od {date}", "none": "nic",
        "taken": "w archiwum jest już plik o tej nazwie",
        "path_link": "link ze ścieżką folderu: {where}",
        "git_before": "Mimir: przed porządkami {date}", "git_after": "Mimir: porządki {date}",
        "git_undo": "Mimir: cofnięte porządki z {date}",
        "git_ok": "Zapisane w gicie.", "git_pushed": "Zapisane w gicie i wysłane na GitHub.",
        "git_push_failed": "Zapisane w gicie na tym komputerze, wysyłka się nie udała.",
        "git_failed": "Git nie zapisał zmian. Punkt powrotu Mimira działa i bez niego.",
        "undone": "Cofnięte. Przywrócone pliki: {n}.", "nothing_to_undo": "Nie ma czego cofać.",
        "left": "Zostawione, bo zmieniły się po porządkach",
        "log_archived": "do archiwum", "log_sorted": "z inboxa",
    },
    "en": {
        "page": "moc/upkeep.md", "log": "moc/change-log.md",
        "page_title": "Upkeep", "log_title": "Change log", "tag": "upkeep",
        "not_due": "Not due yet. Last upkeep: {last}, next from {next}.",
        "ready": "Restore point saved. Waiting in the inbox: {n}.",
        "unfinished": "The previous upkeep ({run}) never finished. Starting fresh, undoing nothing.",
        "no_begin": "Run `begin` first.",
        "broken": "Nothing was archived. Broken rules:",
        "done": "Upkeep finished.",
        "last_next": "Last: {last}. Next: from {next}.",
        "archived": "Moved to the archive", "sorted": "Sorted from the inbox",
        "announced": "Going to the archive next time",
        "announced_how": "Want to keep one? Edit anything in it, or set `horizon: evergreen`.",
        "by_hand": "To move by hand",
        "by_hand_how": "Drag it in Obsidian and the links follow.",
        "untouched": "unchanged since {date}", "none": "nothing",
        "taken": "the archive already has a file with this name",
        "path_link": "a link written with a folder path: {where}",
        "git_before": "Mimir: before upkeep {date}", "git_after": "Mimir: upkeep {date}",
        "git_undo": "Mimir: undid the upkeep of {date}",
        "git_ok": "Saved in git.", "git_pushed": "Saved in git and pushed to GitHub.",
        "git_push_failed": "Saved in git on this computer, the push did not go through.",
        "git_failed": "Git did not save the changes. Mimir's own restore point works without it.",
        "undone": "Undone. Files restored: {n}.", "nothing_to_undo": "Nothing to undo.",
        "left": "Left alone, changed after the upkeep",
        "log_archived": "to the archive", "log_sorted": "from the inbox",
    },
}

MD_LINK_RE = re.compile(r"\]\((?:<([^>\n]+)>|([^)\s]+))")


class UpkeepError(Exception):
    pass


# ---------------------------------------------------------------- state


def load_state(root: Path) -> dict:
    try:
        return json.loads((root / STATE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        raise UpkeepError(f"{STATE} is not valid JSON")


def save_state(root: Path, state: dict) -> None:
    p = root / STATE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def next_run(state: dict) -> _dt.date:
    return vl.parse_date(state["last_run"]) + _dt.timedelta(days=EVERY_DAYS)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hashes(root: Path) -> dict:
    return {f: sha((root / f).read_bytes()) for f in vl.Vault(root).files}


# ---------------------------------------------------------------- git


def _git(root: Path, *args, timeout=60):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git", "-C", str(root), *args], env=env, timeout=timeout,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          encoding="utf-8", errors="replace")


def git_save(root: Path, message: str, push: bool = False):
    """Commit the vault, when the vault is a repo of its own.

    Returns a TEXT key, or None when there is nothing to say. A vault inside a
    bigger repo is somebody else's history, so it is left alone. Pushing only
    ever goes to the remote the user already connected. Git trouble never
    stops an upkeep: the restore point does not depend on it."""
    try:
        top = _git(root, "rev-parse", "--show-toplevel")
        if top.returncode != 0 or Path(top.stdout.strip()).resolve() != root.resolve():
            return None
        git_dir = Path(_git(root, "rev-parse", "--absolute-git-dir").stdout.strip())
        if any((git_dir / busy).exists() for busy in ("MERGE_HEAD", "rebase-merge", "rebase-apply")):
            return "git_failed"
        if _git(root, "add", "-A").returncode != 0:
            return "git_failed"
        if _git(root, "diff", "--cached", "--quiet").returncode != 0:
            if _git(root, "commit", "-q", "-m", message).returncode != 0:
                return "git_failed"
        if not push or _git(root, "rev-parse", "--abbrev-ref", "@{u}").returncode != 0:
            return "git_ok"
        return "git_pushed" if _git(root, "push", "-q").returncode == 0 else "git_push_failed"
    except (OSError, subprocess.TimeoutExpired):
        return "git_failed" if (root / ".git").exists() else None


# ---------------------------------------------------------------- what to archive


def _is_source(rel: str) -> bool:
    return any(rel.startswith(d + "/") for d in vl.SOURCE_DIRS)


def last_touched(root: Path, rel: str, fm: str):
    """The newest sign of life, or None when the note carries no date."""
    dates = [d for d in (vl.parse_date(vl.fm_value(fm, "updated")),
                         vl.parse_date(vl.fm_value(fm, "created"))) if d]
    if not dates:
        return None
    return max(dates + [_dt.date.fromtimestamp((root / rel).stat().st_mtime)])


def _norm(path: str) -> str:
    path = os.path.normpath(path).replace(os.sep, "/").lstrip("/").lower()
    return path[:-3] if path.endswith(".md") else path


def path_links(text: str) -> list:
    """Link targets that name a folder. Links by bare name are not here: they
    survive a move."""
    body = vl.strip_code(text)
    found = [vl.link_target(m.group(1)) for m in vl.WIKILINK_RE.finditer(body)]
    for m in MD_LINK_RE.finditer(body):
        target = unquote(m.group(1) or m.group(2)).split("#", 1)[0]
        if not re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target):  # https:, mailto:
            found.append(target)
    return [f for f in found if "/" in f]


def path_link_problem(vault: vl.Vault, rel: str):
    """The note whose link would break if `rel` moved, or None.

    Obsidian rewrites such links when the human drags the file; a script has
    no business editing their text."""
    folder = rel.rsplit("/", 1)[0]
    for target in path_links(vault.notes[rel]):  # out of the note, relative to its folder
        local = vault.root / folder / target
        if target.startswith(".") or local.exists() or Path(f"{local}.md").exists():
            return rel
    for other, text in vault.notes.items():  # into the note, from anywhere
        base = other.rsplit("/", 1)[0] if "/" in other else ""
        for target in path_links(text) if other != rel else ():
            if _norm(rel) in (_norm(target), _norm(os.path.join(base, target))):
                return other
    return None


def find_moves(root: Path, state: dict, today: _dt.date, lang: str) -> dict:
    """{"move": [(rel, dest)], "announce": {rel: {...}}, "by_hand": [(rel, why)]}"""
    v = vl.Vault(root)
    t = TEXT[lang]
    announced = state.get("announced") or {}
    decided, expired = [], {}
    for rel in v.notes:
        block = rel.split("/", 1)[0]
        if block not in vl.BLOCKS or "/" not in rel or _is_source(rel):
            continue
        fm = v.fm(rel)
        status, horizon = vl.fm_value(fm, "status"), vl.fm_value(fm, "horizon")
        if status == "archive":
            decided.append(rel)
            continue
        if status != "active" or horizon not in EXPIRES or block not in AGE_BLOCKS:
            continue
        touched = last_touched(root, rel, fm)
        if touched and (today - touched).days > EXPIRES[horizon]:
            expired[rel] = touched

    # A link from a living note means "still in use". Maps and the change log
    # list everything, so they do not count. Notes that only hold each other up
    # go together, hence the loop.
    incoming = {}
    for rel, text in v.notes.items():
        if rel.startswith(("moc/", "archive/", "inbox/")):
            continue
        for target in vl.links_in(text):
            hit = v.resolve(target)
            if hit and hit != rel:
                incoming.setdefault(hit, set()).add(rel)
    gone = set(decided)
    while True:
        in_use = [r for r in expired if incoming.get(r, set()) - set(expired) - gone]
        if not in_use:
            break
        for r in in_use:
            del expired[r]

    out = {"move": [], "announce": {}, "by_hand": []}
    for rel in sorted(decided + list(expired)):
        dest = f"archive/{rel}"
        digest = sha((root / rel).read_bytes())
        if rel in expired:
            known = announced.get(rel)
            if not known or known.get("hash") != digest:
                out["announce"][rel] = {"on": today.isoformat(), "hash": digest,
                                        "touched": expired[rel].isoformat()}
                continue
            if (today - vl.parse_date(known["on"])).days < DUE_AFTER:
                out["announce"][rel] = known
                continue
        holder = path_link_problem(v, rel)
        if (root / dest).exists():
            out["by_hand"].append((rel, t["taken"]))
        elif holder:
            out["by_hand"].append((rel, t["path_link"].format(where=f"[[{vl.Vault.stem(holder)}]]")))
        else:
            out["move"].append((rel, dest))
    return out


def with_status_archive(data: bytes) -> bytes:
    """Flip `status:` in the frontmatter and leave every other byte alone."""
    head = re.match(rb"\A---\r?\n.*?\n---", data, re.DOTALL)
    if not head:
        return data
    new = re.sub(rb"(?m)^(status:[ \t]*)[^\s#]+", rb"\1archive", head.group(0), count=1)
    return new + data[head.end():]


# ---------------------------------------------------------------- inbox sorting


def parse_inbox_moves(root: Path, pairs: list):
    """`--move inbox/a.md=work/projects`, checked: the assistant decides where a
    note belongs, this decides whether the move is safe."""
    moves, problems, seen = [], [], set()
    for pair in pairs:
        src, sep, folder = pair.partition("=")
        src, folder = src.strip(), folder.strip().strip("/")
        dest = f"{folder}/{src.rsplit('/', 1)[-1]}"
        block = folder.split("/", 1)[0]
        parts = src.split("/") + folder.split("/")
        if not sep or not src.startswith("inbox/") or ".." in parts or "." in parts:
            problems.append(f"{pair}: use --move \"inbox/note.md=work/folder\"")
        elif not (root / src).is_file():
            problems.append(f"{src}: no such file")
        elif block not in vl.BLOCKS or not (root / block).is_dir() or _is_source(folder + "/"):
            problems.append(f"{src}: `{folder}/` is not one of this vault's blocks")
        elif block == "people" and folder != "people":
            problems.append(f"{src}: people/ has no subfolders")
        elif (root / dest).exists() or dest in seen:
            problems.append(f"{src}: {dest} already exists")
        else:
            seen.add(dest)
            moves.append((src, dest))
    return moves, problems


def rewritten_in_inbox(root: Path, before: dict) -> list:
    """Filling in the frontmatter of an inbox note is sorting. Touching its
    text is not, and the digest check does not look inside inbox/."""
    problems = []
    for rel, old in before["notes"].items():
        p = root / rel
        if rel.startswith("inbox/") and p.is_file():
            new = p.read_text(encoding="utf-8", errors="replace")
            if vl.split_frontmatter(old)[1].strip() != vl.split_frontmatter(new)[1].strip():
                problems.append(f"{rel}: the text changed; only the frontmatter may be filled in")
    return problems


# ---------------------------------------------------------------- report


def _front(title: str, tag: str, today: _dt.date) -> str:
    return (f"---\ntitle: {title}\nstatus: active\ntags: [{tag}]\nhorizon: evergreen\ntype: log\n"
            f"author: assistant\ncreated: {today}\nupdated: {today}\n---\n\n# {title}\n")


def _link(rel: str) -> str:
    return f"[[{rel.rsplit('/', 1)[-1][:-3]}]]" if rel.endswith(".md") else f"`{rel}`"


def report_lines(t: dict, result: dict) -> list:
    out = []

    def section(title, items, how=None):
        if items:
            out.extend(["", f"## {title}", ""] + ([how, ""] if how else []) + [f"- {i}" for i in items])

    section(t["archived"], [f"{_link(new)} (`{old.rsplit('/', 1)[0]}/`)" for old, new in result["move"]])
    section(t["sorted"], [f"{_link(new)} (`{new.rsplit('/', 1)[0]}/`)" for _, new in result["sorted"]])
    section(t["announced"], [f"{_link(r)}: " + t["untouched"].format(date=a["touched"])
                             for r, a in result["announce"].items()], t["announced_how"])
    section(t["by_hand"], [f"{_link(r)}: {why}" for r, why in result["by_hand"]], t["by_hand_how"])
    return out or ["", t["none"]]


def write_report(root: Path, t: dict, result: dict, today: _dt.date, nxt: _dt.date) -> None:
    (root / "moc").mkdir(exist_ok=True)
    page = _front(t["page_title"], t["tag"], today) + "\n" + t["last_next"].format(last=today, next=nxt)
    (root / t["page"]).write_text(page + "\n" + "\n".join(report_lines(t, result)) + "\n", encoding="utf-8")

    bits = []
    if result["move"]:
        bits.append(f"{t['log_archived']}: " + ", ".join(_link(new) for _, new in result["move"]))
    if result["sorted"]:
        bits.append(f"{t['log_sorted']}: " + ", ".join(_link(new) for _, new in result["sorted"]))
    if bits:
        log = root / t["log"]
        if not log.exists():
            log.write_text(_front(t["log_title"], t["tag"], today) + "\n", encoding="utf-8")
        gap = "" if log.read_bytes().endswith(b"\n") else "\n"
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{gap}- [{today}] {t['page_title'].lower()}: " + "; ".join(bits) + "\n")


# ---------------------------------------------------------------- commands


def begin(root: Path, today: _dt.date, lang: str, scheduled: bool = False):
    t, state = TEXT[lang], load_state(root)
    last = vl.parse_date(state.get("last_run"))
    if scheduled and last and (today - last).days < DUE_AFTER:
        return 3, [t["not_due"].format(last=last, next=next_run(state))]
    said = []
    if state.get("pending"):
        said.append(t["unfinished"].format(run=state["pending"]))
    said_git = git_save(root, t["git_before"].format(date=today))
    if said_git == "git_failed":
        said.append(t["git_failed"])

    run = _dt.datetime.now().strftime("%Y-%m-%d-%H%M%S-%f")
    folder = root / RUNS / run
    folder.mkdir(parents=True)
    (root / RUNS / ".gitignore").write_text("*\n", encoding="utf-8")  # restore points stay local
    before = vl.snapshot(root)
    (folder / "before.json").write_text(json.dumps(before, ensure_ascii=False), encoding="utf-8")
    with zipfile.ZipFile(folder / "before.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for rel in before["hashes"]:
            if rel.lower().endswith(".md"):
                z.writestr(rel, (root / rel).read_bytes())
    for old in sorted(p for p in (root / RUNS).iterdir() if p.is_dir())[:-KEEP_RUNS]:
        shutil.rmtree(old)  # our own restore points, never a note

    state["pending"] = run
    save_state(root, state)
    waiting = sum(1 for f in before["hashes"]
                  if f.startswith("inbox/") and f.rsplit("/", 1)[-1] not in vl.INBOX_SYSTEM)
    return 0, said + [t["ready"].format(n=waiting)]


def finish(root: Path, today: _dt.date, lang: str, inbox_moves=()):
    t, state = TEXT[lang], load_state(root)
    run = state.get("pending")
    if not run or not (root / RUNS / run / "before.json").is_file():
        raise UpkeepError(t["no_begin"])
    folder = root / RUNS / run
    before = json.loads((folder / "before.json").read_text(encoding="utf-8"))
    moves, problems = parse_inbox_moves(root, list(inbox_moves))
    problems = vl.check_digest(root, before) + rewritten_in_inbox(root, before) + problems
    if problems:
        return 1, [t["broken"]] + [f"- {p}" for p in problems]

    result = find_moves(root, state, today, lang)
    result["sorted"] = moves
    for old, new in moves + result["move"]:
        (root / new).parent.mkdir(parents=True, exist_ok=True)
        os.replace(root / old, root / new)
    for _, new in result["move"]:
        p = root / new
        p.write_bytes(with_status_archive(p.read_bytes()))

    state.update(last_run=today.isoformat(), announced=result["announce"], last=run)
    state.pop("pending", None)
    nxt = next_run(state)
    write_report(root, t, result, today, nxt)
    (folder / "after.json").write_text(json.dumps(
        {"hashes": hashes(root), "moves": moves + result["move"], "date": today.isoformat()},
        ensure_ascii=False), encoding="utf-8")
    save_state(root, state)
    said = [t["done"]] + report_lines(t, result) + ["", t["last_next"].format(last=today, next=nxt)]
    git = git_save(root, t["git_after"].format(date=today), push=True)
    return 0, said + ([t[git]] if git else [])


def undo(root: Path, today: _dt.date, lang: str):
    """Put the vault back to the last restore point.

    Anything that changed after the upkeep finished belongs to the human and
    stays. Every version this replaces is kept in the run's `undone/` folder."""
    t, state = TEXT[lang], load_state(root)
    run = state.get("pending") or state.get("last")
    folder = root / RUNS / (run or "-")
    if not run or not (folder / "before.json").is_file():
        raise UpkeepError(t["nothing_to_undo"])
    before = json.loads((folder / "before.json").read_text(encoding="utf-8"))["hashes"]
    after_file = folder / "after.json"
    after = json.loads(after_file.read_text(encoding="utf-8")) if after_file.is_file() else None
    now = hashes(root)
    v = vl.Vault(root)
    left, restored = [], 0

    def edited_since(rel):
        return after is not None and after["hashes"].get(rel) != now.get(rel)

    def set_aside(rel):
        spot = folder / "undone" / rel
        spot.parent.mkdir(parents=True, exist_ok=True)
        os.replace(root / rel, spot)

    # where every file that left its place is now
    moved = {old: new for old, new in (after["moves"] if after else [])}
    fresh = [f for f in now if f not in before]
    by_hash = {}
    for f in fresh:
        by_hash.setdefault(now[f], f)
    for old, h in before.items():
        if old not in now and old not in moved and h in by_hash:
            moved[old] = by_hash[h]

    with zipfile.ZipFile(folder / "before.zip") as z:
        kept = set(z.namelist())

        def put_back(rel):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(z.read(rel))

        for rel, h in before.items():
            if rel in now:
                if now[rel] == h or rel not in kept:
                    continue
                if edited_since(rel):
                    left.append(rel)
                    continue
                set_aside(rel)
                put_back(rel)
                restored += 1
                continue
            new = moved.get(rel)
            if new and new in now:
                if edited_since(new):
                    left.append(new)
                    continue
                if rel in kept:
                    set_aside(new)
                    put_back(rel)
                else:
                    (root / rel).parent.mkdir(parents=True, exist_ok=True)
                    os.replace(root / new, root / rel)
                restored += 1
            elif rel in kept and after is None:
                put_back(rel)  # vanished during a run that never finished
                restored += 1
        # notes the run wrote; anything else that is new was put there by the human
        gone, ours = set(moved.values()), (t["log"], t["page"])
        for rel in fresh:
            if rel in gone or rel not in v.notes:
                continue
            if rel not in ours and vl.fm_value(v.fm(rel), "author") != "assistant":
                continue
            if edited_since(rel):
                left.append(rel)
            else:
                set_aside(rel)

    state.pop("pending", None)
    if after:  # a run that never finished announced nothing and moved nothing
        state.pop("last", None)
        state.pop("announced", None)
    save_state(root, state)
    said = [t["undone"].format(n=restored)]
    if left:
        said += [t["left"] + ":"] + [f"- {f}" for f in sorted(left)]
    git = git_save(root, t["git_undo"].format(date=after["date"] if after else today), push=True)
    return 0, said + ([t[git]] if git else [])


def plan(root: Path, today: _dt.date, lang: str):
    result = find_moves(root, load_state(root), today, lang)
    result["sorted"] = []
    return 0, report_lines(TEXT[lang], result)[1:]


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="Keep a Mimir vault tidy, every two weeks.")
    ap.add_argument("command", choices=("begin", "finish", "undo", "plan"))
    ap.add_argument("--vault", default=str(here.parent if here.name == ".mimir" else "."),
                    help="vault folder (default: the one this script lives in)")
    ap.add_argument("--scheduled", action="store_true", help="with begin: stop if the last run was under two weeks ago")
    ap.add_argument("--move", action="append", default=[], metavar="INBOX_NOTE=FOLDER",
                    help="with finish: sort one inbox note into a block, repeatable")
    ap.add_argument("--today", help="YYYY-MM-DD, for tests")
    ap.add_argument("--lang", choices=sorted(TEXT), help="language (default: the vault's)")
    args = ap.parse_args(argv)

    root = Path(args.vault).expanduser().resolve()
    today = vl.parse_date(args.today) if args.today else _dt.date.today()
    if not (root / "inbox").is_dir() or not (root / "archive").is_dir() or today is None:
        print(f"No Mimir vault at {root}" if today else "--today must be YYYY-MM-DD", file=sys.stderr)
        return 2
    lang = args.lang or vl.vault_language(root)
    try:
        if args.command == "begin":
            code, said = begin(root, today, lang, args.scheduled)
        elif args.command == "finish":
            code, said = finish(root, today, lang, args.move)
        elif args.command == "undo":
            code, said = undo(root, today, lang)
        else:
            code, said = plan(root, today, lang)
    except UpkeepError as e:
        print(str(e), file=sys.stderr)
        return 2
    print("\n".join(said))
    return code


if __name__ == "__main__":
    sys.exit(main())
