# MyDJ overnight report, 2026-12-11

Good morning. **Turn your volume down before you play anything below.**

Everything is on branch `overnight-2026-12-11` (not pushed, not merged). The full write-up is
section 19 of `BUILD-NOTES.md`.

## Listen to these first

Each file has every transition of one set, cut 14 seconds before and after, with a cue sheet
next to it saying what MyDJ did and why.

1. `C:\Users\gamin\Documents\Projects\MyDJ\mixes\overnight-2026-12-11\whole-library.mp3` (mixed genres, the hardest case)
2. `C:\Users\gamin\Documents\Projects\MyDJ\mixes\overnight-2026-12-11\rap.mp3` (hype)
3. `C:\Users\gamin\Documents\Projects\MyDJ\mixes\overnight-2026-12-11\popfolk-turkish-greek.mp3`
4. `C:\Users\gamin\Documents\Projects\MyDJ\mixes\overnight-2026-12-11\pop-dance.mp3`
5. `C:\Users\gamin\Documents\Projects\MyDJ\mixes\overnight-2026-12-11\chill.mp3`

Cue sheets: the same paths with `.cues.txt`. What to listen for: the two new soft moves, ease
and filter out (do they feel like a DJ, or like CapCut?), and whether songs now leave and land
in the right places.

## What changed

- **Structure.** Every bar is labelled (intro, verse, build, chorus, drop, breakdown, bridge,
  outro) on an 8-bar phrase grid. MyDJ leaves at the end of a phrase or section, never from
  inside a fade-out, and never in the middle of a build. B lands on a chorus, drop or verse,
  never on its outro, and long intros are skipped. Loops only take steady, full bars: never a
  fading outro, never a single boom.
- **Rewind is gone** completely.
- **Tempo and key fit** (half and double time, Camelot rules). Perfect pairs get the
  showpieces. Back and forth happens only on perfect pairs and on a phrase line. Poor pairs get
  no loops and no layering.
- **New moves:**
  - *Ease*: a gentle volume and low-pass ease-out, with B creeping in.
  - *Filter out*: A's bass drains away under a high-pass, then B drops in.
  - *Bass swap*: a phrase-long blend on perfect pairs, where the basslines swap on the one.

  Fades are now rare: 1.7 per 100 transitions in the audit, against 5.0 before. Transition
  length follows the genre.
- **Automatic genres**, heard from the language that is sung, rap against singing, the kick and
  the brightness. None of your files had genre tags. Your own genre always wins.
- **Focus picker on the Deck** (in the UP NEXT card): pick a vibe or a genre. The songs that
  fit play next and the rest wait at the end.
- **Remix moments** now build into choruses and drops.
- **Move model v2**, trained on 2,093 judged transitions from your songs.

## Scores, before and after

The judge's average over 40 fixed pairs of your 205 songs:

| | Seed 11 (held out) | Seed 33 (tuning) |
|---|---|---|
| Before | 85.9 (F: 3) | 82.2 (F: 5) |
| After | **90.3** (F: 2) | **87.6** (F: 3) |

The DJ-sense audit counts problems per 100 transitions, before and after:

| Problem | Before | After |
|---|---|---|
| Loop on a bad bar | 13.3 | 0 |
| Leaving from inside a fade-out | 13.3 | 0 |
| Fancy move on a pair that doesn't fit | 23.3 | 0 |
| Off the phrase grid | 68.3 | 35 |

## Not done, or not perfect

- **Soft moves still dominate mixed sets.** About 70% of random pairs in your library do not
  fit by tempo or key, so ease and filter out carry most of them. In the listening pack they
  are 19 of 30 transitions. Lyric loops now only happen on pairs that fit, so mixed sets get
  fewer of them. If you miss them, that rule is the one to loosen (`src/mydj/compat.py`).
- **A few failures remain** on the benchmarks: 5 F grades across 80 pairs, all ease, all where A
  drops off or B starts thin.
- **Section labels are a heuristic.** The judge cannot hear structure, so the audit checks
  those rules, not the score.
- **Genre detection is weak for Dance.**
- **The focus picker was not clicked in the running app.** It was type-checked, built and
  tested on the engine side.
- **Nothing was played.** All checks were done on files.
- **A temporary git worktree is left over** (the old code, used for the before scores) at
  `C:\Users\gamin\AppData\Local\Temp\claude\s\848753167492\scratchpad\base`. The safety hook blocked a
  forced remove. When you like: `git worktree remove --force <that path>`, then `git worktree prune`.

## Checks run

- svelte-check: 0 errors. cargo check: passes. The production frontend build passes.
- Secrets scan of the changed files: nothing found.
- No dependencies were added or changed.
- The one new app command (`set.focus`) goes through the existing allow-list and validates its
  input.
- No em or en dashes, and no forbidden names, in the changed files.

## Research behind it

- Kim et al., ISMIR 2020: DJs change tempo by less than 5% in 86% of real transitions.
- Phrase mixing guides (Native Instruments, DJ.Studio, Digital DJ Tips), and Mosaikbox (TU Wien
  2024).
- Harmonic mixing rules (Mixed In Key, DJ.Studio).
- Structure from self-similarity and novelty (Foote; Serra et al.; MSAF).

The PC shuts down 5 minutes after this report was written.
