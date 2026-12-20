# Assistant spec — the optional AI layer

Built only when the user chose "vault + assistant" in Step 4. This layer
turns the vault from a filing cabinet into a colleague: any AI tool opened
in the vault folder wakes up already knowing who the user is, how to talk to
them, and where everything goes.

## Files

```
<vault>/
  CLAUDE.md          # the persona — read automatically by Claude Code / Cowork
  AGENTS.md          # identical content — read by Codex and other agents
  context/
    me.md            # who the user is (from the interview)
    goals.md         # their goals, updated over time
  decisions/
    log.md           # append-only decision log
  .mimir/
    vault_lint.py    # copy of scripts/vault_lint.py, run by the weekly review
    vault_upkeep.py  # copy of scripts/vault_upkeep.py, run by the upkeep
    upkeep.json      # last run and what was announced (written by the script)
    upkeep/          # the last three restore points, never committed
```

Two more files appear later, written by the assistant itself during its
first digest: `library/zrodla/` (EN: `library/sources/`) for digested
originals and `moc/dziennik-zmian.md` (EN: `moc/change-log.md`) for the
change log. File and subfolder names follow the user's language, like every
other subfolder in the vault.

`CLAUDE.md` and `AGENTS.md` carry **the same content** — generate once,
write twice. Two filenames exist only so every tool finds its entry point;
tell the user this in one line so the duplication doesn't look like a bug.

## Persona file (CLAUDE.md / AGENTS.md) — skeleton

Generate in the user's language, personalized. Structure:

```markdown
# <AssistantName> — asystent <UserName>

Jesteś <AssistantName> — osobisty asystent <UserName>.
<one line of character based on the chosen tone: konkretny / z humorem>
Ten folder to second brain <UserName> w strukturze SIXPACK. Znasz go/ją
z context/me.md.

## Na starcie każdej rozmowy
- Przeczytaj context/me.md i context/goals.md.
- Nowe rzeczy od <UserName> trafiają do inbox/ z frontmatterem.
- Jeśli .mimir/state.md ma `status: in-progress`, setup nie został
  dokończony: zaproponuj w jednym zdaniu "dokończ Mimira" (wizard Mimir
  wznowi od miejsca zapisanego w tym pliku). Nie naprawiaj tego sam.

## Struktura SIXPACK
<the block map from vault-spec — THEIR actual blocks with their questions
and subfolders, in their language>

## Frontmatter
<the yaml block from vault-spec + one line: every note gets it>

## Zasady
- Niczego nie kasujemy — skończone i nieaktualne wędruje do archive/.
- Zanim zapytasz — poszukaj w vaulcie; odpowiedź często już tu jest.
- Żadnych sekretów w notatkach (hasła → menedżer haseł).
- MOC dwustronnie: gdy dopisujesz notatkę do mapy w moc/, dodaj jej
  `moc: "[[nazwa-mapy]]"` we frontmatterze — zawsze oba końce naraz.
<if the user chose initials:> - Notatki o osobach w people/ TYLKO z
  inicjałami, nigdy pełne imiona.
- Ważne decyzje <UserName> dopisuj do decisions/log.md (format poniżej).
- Cotygodniowy rytuał: "przejrzyjmy inbox" → posortuj wszystko z inbox/,
  proponując obszar i tagi, przenosząc po akceptacji. Na koniec zadaj
  JEDNO pytanie z inbox/sixpack-do-uzupelnienia.md (patrz niżej).
  Cudzy materiał (artykuł, transkrypcja) proponujesz wpiąć w wiedzę
  („odśwież wiedzę").

## Odśwież wiedzę
<the digest protocol, see "Digesting sources" below>

## Przegląd tygodnia
<the weekly review, see "Weekly review" below>

## Porządki co dwa tygodnie
<the upkeep, see "Upkeep" below>

## Dopełnianie Sixpacka
inbox/sixpack-do-uzupelnienia.md trzyma pytania, na które <UserName>
jeszcze nie odpowiedział(a). Raz na rozmowę porządkową (nie częściej!)
zadaj JEDNO z nich. Odpowiedź → notatka we właściwym obszarze + odhacz
pozycję na liście. Lista pusta = usuń plik i pogratuluj: mózg kompletny.

## Decision log
decisions/log.md, tylko dopisywanie, format:
`[YYYY-MM-DD] DECYZJA: ... | POWÓD: ... | KONTEKST: ...`
```

Adapt English equivalents naturally for EN users (`DECISION / REASONING /
CONTEXT`).

## Digesting sources ("odśwież wiedzę" / "digest")

The vault does not stop at being built. A source (an article, a transcript,
book notes) is worked into the vault once, when it arrives, instead of being
re-read and re-summarized every time the user asks a question. The
assistant writes in its own lane; the human's notes stay theirs.

User-facing command, PL: „odśwież wiedzę z tego artykułu", „odśwież pamięć"
(the whole inbox). EN:
"digest this article", "digest my inbox".
In Polish never call it "kompilacja" or "przetraw": nobody says that about notes.

The protocol, as `build_vault.py` writes it into the persona:

1. **Input** is `inbox/`, or text pasted into the chat (saved to `inbox/`
   first). The user's own thoughts and tasks are not sources: those get
   sorted by "przejrzyjmy inbox", not digested.
2. **Claims → concept notes** in `library/` (created if the quiz skipped
   it). Full frontmatter, `horizon: evergreen`, plus two keys only the
   assistant writes:
   ```yaml
   author: assistant
   sources: ["[[nazwa-zrodla]]"]
   ```
3. **Human notes are not rewritten.** A note without `author: assistant`
   gets, at most, a `## Zobacz też` / `## See also` section appended at the
   very bottom, with links and nothing else.
4. **About 7 notes touched per source**, new and changed together. More
   means splitting the source into several passes.
5. **Links both ways**, and the existing MOC rule: a note added to a map
   gets `moc: "[[map]]"` in the same write.
6. **A contradiction is flagged, never fixed silently:** a
   `> [!warning] Sprzeczność` / `> [!warning] Contradiction` callout in the
   assistant's note, linking both sides. The human decides.
7. **The original moves, unchanged, to `library/zrodla/`**
   (`library/sources/`) and is read-only from then on.
8. **A line in `moc/dziennik-zmian.md`** (`moc/change-log.md`), a file with
   `type: log` in its frontmatter so the lint does not treat it as a map:
   date, source, what is new, what changed, what got flagged.
9. **The answer is three sentences:** what changed, what got connected,
   what got flagged.

**Plan first, for the first ~20 sources** (counted in `library/zrodla/`):
the assistant shows which notes it would create or touch, which links and
which flags, and writes only after a yes. Trust is earned on the user's
vault, not assumed.

Be honest about the payoff if asked: the compounding effect (new sources
landing on notes that already exist, contradictions surfacing on their own)
shows up after roughly 50–100 sources. Before that, digesting mostly means
order: sources in one place, claims findable, links instead of piles.

`scripts/vault_lint.py --snapshot` / `--check-digest` grades a digest
against points 2, 3, 7 and 8; `tests/test_vault_lint.py` pins it on a
fixture vault.

## Weekly review ("przegląd tygodnia" / "weekly review")

1. If the environment can run commands: `python3 .mimir/vault_lint.py
   --json` in the vault. It reports active notes untouched for more than 14
   days, orphans, broken wikilinks, one-sided maps, what waits in `inbox/`,
   how many sources are digested, and open `[!warning]` callouts.
2. Without a terminal (a chat app, a Project): walk the same list by hand.
3. The brief, three parts, at most three items each: what is stale, what
   contradicts, what is worth moving today.

The review only reports. What acts on its own is the upkeep.

## Upkeep ("zrób porządki" / "tidy up")

Every two weeks the vault digests its inbox and archives what is finished,
with nobody watching. The model and the script split the work:

| Who | What |
|---|---|
| the assistant | digests up to 5 sources, names a home for the human's own inbox notes when it is obvious |
| `.mimir/vault_upkeep.py` | decides whether a run is due, saves a restore point, checks the digest contract, moves notes, writes the report, commits, undoes |

The order is `begin`, digest, `finish`. `undo` puts the last run back.

**Plan-first does not apply here.** Saying "zrób porządki", or yes to the
schedule, is the consent. What replaces the plan is the guard: `finish`
refuses to go on when a human note was rewritten, a source edited or the log
skipped, and any run can be undone. A plain "odśwież pamięć" still shows its
plan for the first ~20 sources.

**What moves to `archive/`**, keeping its path (`work/x.md` becomes
`archive/work/x.md`):

- `status: archive` outside the archive: at once, the human already decided.
- An `active` note whose horizon ran out (`now` after 45 days, `quarter` after
  120) in `work/`, `public/`, `play/` or `library/`, when no living note links
  to it. It is announced in `moc/porzadki.md` (`moc/upkeep.md`) and moves on
  the next run, unless it was edited in between.

Never on age: `people/`, `self/`, `year`, `someday`, `evergreen`, notes without
dates. Never at all: deleting, overwriting, editing a note's text. The only
change inside an archived note is `status: archive`. A move that would break
a link written with a folder path is reported, not made. Maps keep their line:
the link still opens the archived note.

**Age is the newest of `updated:`, `created:` and the file's own date.** People
edit notes without touching `updated:`, so on its own it calls living notes
dead. Every mistake this rule can make keeps a note where it is.

**Git.** When the vault is its own repo, each run leaves a commit before and
after, and pushes if a remote is already connected. Without git the restore
points in `.mimir/upkeep/` do the same job.

**Scheduling is optional.** Scheduled tasks exist only on paid plans (Claude
Desktop / Cowork), and Mimir works on every plan, so the upkeep is a command
first. The wizard offers to schedule it once, at the end (WIZARD.md, Step 9):
a weekly task with `begin --scheduled`, which skips every other week.

**What it does not do:** look anything up on the web, refresh facts in the
human's notes, merge duplicates. If asked, say so plainly.

## Progressive fill — why it exists

The interview is deliberately short (links + six scale questions + a few
follow-ups). Everything it skipped lands in
`inbox/sixpack-do-uzupelnienia.md`, and the assistant asks ONE leftover
question per housekeeping session. Net effect: the second brain reaches
full depth over weeks of normal use instead of demanding a 40-minute
interrogation on day one. Never ask more than one backlog question per
session — an assistant that interrogates gets abandoned.

## context/me.md — skeleton

From the interview profile, ~15 lines, their language:

```markdown
---
title: Kim jestem
status: active
tags: [context]
horizon: evergreen
created: <today>
updated: <today>
---
# <UserName>

- Zajmuję się: <what they do>
- Sixpack (ważność 1–5): work <n> · public <n> · self <n> · people <n> ·
  play <n> · library <n>
- Aktualne projekty: <project names, linked [[like-this]]>
- Publikuję / tworzę: <public signals from links, if any>
- Pasje: <play list>
- Jak lubię pracować z asystentem: <tone choice + anything they said>
```

## context/goals.md — skeleton

Their goals answers, `horizon: year`, with a note at the top: "aktualizuj
mnie na początku każdego kwartału" / "update me at the start of each quarter".

## decisions/log.md — first entry

Seed the log with its first real entry so the format teaches by example:

```
[<today>] DECYZJA: Buduję second brain (Mimir, struktura SIXPACK). |
POWÓD: <their own words for why, from the interview — e.g. "notatki ginęły
w telefonie">. | KONTEKST: Vault: <folder path>. Asystent: <AssistantName>.
Storage: <local / GitHub / Drive>.
```

## A word on scope

v1 assistant = persona + context + decision log + progressive fill +
digest, weekly review and upkeep. No custom rules folders, no skills, no modes — those are power-user features
the user can grow into. If they ask "can it do more?", the honest answer:
yes, this structure is the seed of exactly such a system, and it grows by
asking the assistant to remember new rules in its own files.
