# MyDJ build notes, v8 (2026-12-08, overnight)

Everything below was built while you were away. None of it has been listened to by a person yet:
the checks are measurements, not ears. Turn the output down before the first listen.

A backup of every source file from before this session is in `_backup/pre-2026-12-08.tgz`, and
the old app icons are in `_backup/icons-pre-logo/`.

## 1. Leftovers from last session

| Item | State |
|---|---|
| YouTube downloads not showing in the library (Windows path bug) | Fixed. The engine now says which folder it saved to, and the library adds it. |
| "Add to set" always failed | Fixed. `set.append` was missing from the engine allow-list in the Rust core. |
| Learning faster: start after a few songs | Already there. A set starts once 4 songs are learned, and the rest join in the background. |
| Bilionera's missing vocal | Its vocal stem is healthy after re-learning. New guard: if a song has sung lines but a silent vocal stem, the stem is thrown away and split again. |
| Mashup dead air (Diskoteka into GRADSKI) | That pair now plans a vocal-over-loop, and its level holds. |
| Re-rendering every later song after a request | Fixed. Rendered songs are cached relative to their own start, and planned moves are reused, so a request only re-renders its neighbours. |
| Engine crash | The app restarts the engine by itself (up to 5 times a minute). |
| Python changes needed an app restart | The engine reloads its mixing code when files change. |
| "Holy remix" moments | Not done. See section 9. |

## 2. Research (what the new moves are based on)

- Kim et al., ISMIR 2020, a study of real DJ mixes (arxiv.org/abs/2008.10267). Tempo is changed by
  less than 5% in 86% of transitions, keys are almost never shifted, and cue points and transition
  lengths fall on 32-beat phrases.
- Digital DJ Tips and We Are Crossfader. A proper echo out is a single beat echoed while the next
  track lands on the one, not a long tail. Bass-swap blends run 8 to 16 bars. Filter sweeps take
  one track out with a high-pass while the other comes in with a low-pass, and snap open on the drop.
- Scratch technique: baby, chirp, transformer and flare. A record moves with an eased (cosine)
  motion, and its sound gets duller as it slows down.
- Loops: the seams sit on a hit and on zero crossings, with a few milliseconds of crossfade.

## 3. Transitions (the engine, "v8")

**Removed:** the long echo out, which you said sounds bad. Scratch-in, spinback and brake are also
off as transitions. Scratches now only happen over a loop (the lyric loop) and on the FX pad.

**Fade** is now a last resort: it only happens when nothing else fits, for example two
very different tempos with vocals running to the very end.

**New moves:**
- **Cut on the one.** A finishes its phrase and B's drop or hook hits exactly on the bar line, at
  full level, with a short reverb wash of A's last beat. It is only used when B has a real "bang"
  (its first big hit, at least 4 dB louder than the bars before) or lands on its hook.
- **Echo cut.** A's last beat echoes three times, high-passed so it never muddies B's kick, while
  B lands on the one. This replaces the old echo out.
- **Filter swap.** B comes in without its bass while A plays on, the bass swaps on a bar line, A
  thins to its top end and leaves as B opens on the one.

**Smoothness rules (your "everything needs to be smooth"):**
- A never stops mid-line. Its voice finishes its line, or it is looped, before B takes over.
- B's first hit is not filtered or faded, so a bang is heard at full level exactly when A leaves.
- Blends and swaps keep A's bass until B actually plays loud. A soft B intro used to leave a
  sag of several seconds.
- Blends and swaps are avoided when B's lead-in is mostly voice. That voice waits for A's to
  finish, so B would come in thin.
- Loop rolls only on songs with a very steady beat grid. Loop seams snap to the nearest hit and
  zero crossing, which removes the clicks.
- Songs whose voice runs to the very end can now hand over on their last bar line, instead of
  fading.

**Mood scores** (higher means picked more often):

| Move | Chill | Normal | Hype |
|---|---|---|---|
| Blend | 5.5 | 4 | 2.5 |
| Mashup | 3.5 | 4 | 4 |
| Filter swap | 3.5 | 3.5 | 3 |
| Lyric loop | 3 | 5.5 | 6.5 |
| Vocal over loop | 2 | 4 | 4.5 |
| Echo cut | -1.5 | 0 | 1 |
| Cut | -2.5 | 0.5 | 2 |
| Bend | 2 | 2 | 1.5 |
| Fade | -1 | -2 | -3 |

## 4. Genres

- Playlists carry a genre, and sub-playlists inherit it. You can also tag a single song.
- MyDJ keeps each genre together in a block. A set with Bulgarian and Pop songs plays one block,
  then the other. Tested with 12 songs, 6 of each: 1 genre change in Normal and Chill, 2 in Hype
  (its energy wave).
- At a genre change it prefers a cut, an echo cut or a filter swap, and avoids a mashup: two
  styles' voices over each other sound wrong.

## 5. Library

It works like a file explorer:
- Playlists are folders, and you can nest them.
- Open a playlist with a click. The breadcrumbs take you back up.
- Each playlist can be renamed, deleted (its songs stay in the library), given a genre, or have a
  playlist made inside it.
- Pick songs with the boxes to add them to a playlist, tag their genre, or remove them.
- Folders on disk are listed too, and "Make it a playlist" turns one into a playlist.
- Columns (title, genre, BPM, key and time) sort with a click, and there is a genre filter.
- "Prep this" builds a set from the playlist you are in, and genre tags go to the engine.
- Only the rows on screen are drawn, so large libraries stay fast.

Playlists live in the app's settings, and nothing on disk is moved.

## 6. Deck

- **Reset decks.** This stops the music and takes every song off the decks. Press it twice: the
  first press arms it for 4 seconds.
- **Live FX pad.** This works on the master, in time with the song that is leading:
  - a filter (left is low-pass, right is high-pass; double-click resets it);
  - a beat echo whose tail rings out when you turn it off;
  - beat rolls (1/4, 1/2, 1 and 2 beats, held down);
  - a scratch in two styles, baby or chirp.

  The set keeps running underneath (slip mode), so letting go drops you back where it would be.
  The scratch is synthesised from the last beat with vinyl-like motion and tone.

## 7. Speed and resources

- A request or an added song only re-renders the songs next to it, not the whole rest of the set.
- The rendered-audio cache now has a 2 GB cap. It was 4.15 GB. Old renders go first, and the
  playing set always stays. Leftover stream files are cleared when the engine starts.
- The graphics-card helper (the vocal splitter) shuts down after 90 s with nothing to do. That
  frees about 1 GB of video memory and several hundred MB of RAM, and it starts again when needed.
- Library rows are drawn only when visible.

## 8. Logo

The logo is a record with its cue point cut in at one o'clock: the spot where a DJ lands the next
song. It is orange on off-black. It is now the app icon, the sidebar mark and the favicon. The files
and usage rules are in `branding/`, with the three explored directions in `branding/concepts/`.
No trademark search has been done.

## 9. Not done, or open

- `overnight.log` says the previous overnight run stopped at the 5-hour usage limit. I left it and
  `overnight.err` in place: they are yours.

- **Nobody has listened to v8.** The measurements are clean (section 10), but a move that measures
  clean can still sound wrong. The first listen decides. To change how often a move is picked,
  edit the scores in `src/mydj/mood.py`.
- **"Holy remix" moments**, meaning a long remix section when a pair is perfect, were not built.
  The parts exist (lyric loop with a chirp scratch, mashup), but not the combined showpiece.
- The **"quick scan"** idea from last session, ordering a set from rough analysis before full
  learning, was not built. It was never approved.
- The Rust changes (FX pad, engine restart, allow-list) need the app rebuilt. `cargo check` passes
  but the app was not launched, because that would start audio.
- `@sveltejs/kit` has 5 advisories, all in server features this app does not use (it has no
  server). Upgrading to 3.1.1 clears them, but it is a major version and was not done.

## 10. How it was tested

Nothing was judged by ear. Every check is a measurement on rendered audio:

- `tools/eval_engine.py` plans every pair and 10 playlists per mood across your three folders
  (YT7th, Vibe and recap2025: 168 songs, all learned by the end), then renders 30 transitions and
  measures them. `tools/dev/diag.py "<A>" "<B>" [mood]` prints the loudness of one transition in
  100 ms steps, and was used to track down every hole below.
- The vocal tests in `tools/test_check_vocals.py` pass (7 of 7).
- `svelte-check`: 0 errors. `cargo check`: passes.

Final run (v8h, 168 songs):

| Check | Result |
|---|---|
| Two voices at once | 0.00 s over 30 transitions |
| Clicks | 0 |
| A cut mid-line | 1 (a fade between 139 and 92 BPM, see below) |
| Beat offset, median | 20 ms |
| Both basslines at once | 1.0 s in total (was 9.3 s in v8f) |
| Level dip at the handover, median | -2.9 dB (v8f: -5.4 dB) |
| Dips deeper than -20 dB | 2 of 30 (v8g: 5 of 30) |
| Falling back to "nothing fits" | 0 to 1.4% of transitions |

**New in the last round, from the measurements** (`src/mydj/levels.py`): MyDJ now knows how loud
each bar's beat is without the voice, and where each song's music really ends. So it:
- never loops a bar whose beat is near silent, or that has a beat stop in it (a loop of a pause
  plays a hole over and over);
- never lands B on a silent opening, or on a bar that is loud only because of its voice;
- never plans an exit in the silence after a song ends;
- in a last-resort fade, brings B in on its first full bar instead of a quiet first second.

**Still measured as dips, left as they are:** the two deepest are the songs' own pauses (POV takes
a short breath right before its drop) and a soft passage in Let It Happen's slowed edit. A fade
between very different tempos (Feel Good Inc. into Got 2 Luv U) lowers A's last line under the
fade, which the checker counts as a cut. Shortening the fade would only make it abrupt.

**Security** (no network code changed): secrets scan clean (no keys in project files), dependency
scan found 9 advisories with none reachable in this app (see section 9), and the insecure-defaults
audit of the Rust core confirmed no findings.

## 11. v9 (after your first listen, 2026-12-08)

**What you said:** echo cut and cut on the one rarely fit; the lyric loop should keep changing
and be scratched right into B's drop; bend and lyric loop are the best; fades feel like CapCut.

**Lyric loop, rebuilt.** A's last line loops and changes shape until B's drop:
- "build": the line, then a roll that gets faster and faster;
- "halves": the line chopped into halves and quarters;
- "tease" (4 bars): the line three times, then a roll.

The line is scratched (chirp) over the last two beats and ends exactly on B's drop, where the
mixer goes fully to B: bass, mids and voice all open on the one. Under the loop plays either B's
own lead-in (bass half down, opening up) or A's own beat under a closing filter. In the second
form the two beats never play together, so it works between any two tempos. That is what lets it
replace fades.

**New move: Roll into drop.** A's last bar loops and rolls faster and faster (1/2, 1/4, 1/8)
under a rising high-pass, then B's drop slams in on the one. It needs no beatmatch, so it also
replaces fades and cuts between songs that do not match.

**Scores** (higher means picked more often):

| Move | Chill | Normal | Hype |
|---|---|---|---|
| Echo cut | -4 | -3 | -3.5 |
| Cut | -5 | -3 | -3 |
| Fade | -3 | -4 | -5 |
| Roll into drop | -1.5 | 0.5 | 2 |

**Measured** (v9b, 168 songs, 30 rendered transitions): no dips deeper than -20 dB (v8h had 2),
median dip -4.8 dB, 0 clicks, 0 s of two voices at once. 2 mid-line flags: a "halves" lyric loop,
which chops the line on purpose, and a fallback fade. Cut and echo cut went from about half of hype
transitions to about a quarter, before the last score cut.

**Samples to listen to** (turn the volume down first): `_eval/v9/*.wav`, one per new move.

## 12. v10 (after your second listen, 2026-12-08)

**Fixes from what you heard:**
- **Lyric loop picks whole lines.** POV into goosebumps looped the cut-off tail of the line
  before. A loop's seams now have to fall in the singer's breath. The loop may start up to a beat
  before the bar line (a pickup), so it keeps its place on the beat and its words stay whole. The
  "halves" shape only runs when the first half of the line is fully sung.
- **Roll into drop runs at B's tempo** for its fast end (B's bar, or half or double of it, when
  within 15%), so the roll's rhythm is B's when B lands.
- **Bend is smoother.** In the last bar of the slowdown, the loop is already at B's tempo, and B's
  beat now slides in under it (no bass, fading up, voice held back) instead of starting cold.

**New moves:**
- **Drums in.** B's drums alone ride under A for the last bars (kick light), then all of B lands on
  the one as A leaves. MyDJ now keeps the drum stem from every split (the same split as the vocals,
  no extra time). All 168 songs were filled in.
- **Back and forth.** A and B take turns, A, B, A, B (a bar each, or half bars in short moves), then
  B takes over. Only when both are loud on those bars and the keys are 3 or fewer steps apart.
- **Rewind.** A is spun back for one beat and its last two bars play again, best when they are the
  start of its hook. The replay's last half bar rolls into B's drop. Off in Chill.
- **Teaser.** Two bars of B's hook, voice only, sung over an instrumental stretch of A before the
  switch. Rare (about 1 transition in 130), because it needs two bars where A does not sing and
  MyDJ will not cut A's words to make room.

**Bug fixed:** on Windows, a venv's `python.exe` is a launcher that runs the real interpreter as
its child. Stopping the GPU helper, or the engine on app exit, killed only the launcher and left
the real process running, still holding the graphics card. Both now kill the whole process tree.
This is why one song's split hung for 37 minutes. It also means the idle GPU shutdown from v8 did
not always free the video memory before this fix.

**Measured:** move counts on 168 songs (10 playlists per mood). In Hype, for example: roll into
drop 18, lyric loop 15, rewind 7, echo cut 5, cut 4, drums in 4, back and forth 2. The audio
checks did not run: Claude Code stopped the render half of the evaluation because the PC was low
on memory. The new moves were checked one by one with `tools/dev/diag.py` (no holes caused by the
moves themselves). Samples: `_eval/v10/*.wav`.

## 13. v11 (after your third listen, 2026-12-08)

- **Drums in:** B's voice now comes in with its first line once A has finished singing, up to one
  bar before the drop (a pickup), instead of waiting for a line after the drop. Every bar B's voice
  would still be late costs this move score, so MyDJ picks drum-ins where B sings soon after the drop.
- **Back and forth (redone after your fourth listen):** trading whole songs dipped the level and
  jumped back at the end. Now both beats ride together as in a blend (B fades up, the bass swaps
  on the middle bar line, A fades down), and only the voices take turns, A, B, A, B, then B keeps
  the mic. Measured on Heartbeat into Billie Jean: the level stays within -4 to +4 dB the whole way.
- **Drums in, voice sooner:** A now finishes a phrase around the middle of the move; its voice
  fades there while its music plays on, and B's lyrics come in with B's next line. Measured: B's
  voice starts at 25% to 78% of the move, 2.6 to 9.2 s before the drop.

Samples: `_eval/v11/trade.wav` and `_eval/v11/drums_in.wav` (both forced onto their pairs for testing).

## 15. Thumbs, last-resort cuts, and the roll gate (2026-12-08)

- **Thumbs up and down** sit under the move name in the mixer, from when a transition starts until
  40 s after it ends. Votes go to `%LOCALAPPDATA%\MyDJ\ratings.jsonl`. A thumbs down on a pair
  keeps that move away from those two songs; all votes slowly raise or lower how often each move
  is picked (at most 2.5 points either way). See `src/mydj/ratings.py`.
- **Echo cut and cut on the one are last resorts:** the planner drops them whenever any other move
  works, and they no longer get a bonus at genre switches (rewind does instead).
- **Roll into drop needs related tempos:** B's beat must be the same as A's, or half or double,
  within 15%. Club Bizarre (161 BPM) into I Don't Care (102 BPM) rolled at A's speed and crashed
  into B. That pair now gets a rewind, and a rewind between unrelated tempos plays its replay out
  and drops B clean instead of rolling into it. Sample: `_eval/v12/bizarre_rewind.wav`.

## 16. Soft songs, B's voice, saved sets, speed (2026-12-08, while you were listening)

- **B's voice no longer goes missing.** 96 of 179 songs have a vocal "line" over 20 s long (the
  analysis glues a verse together). B's voice waited for that line to end: Stay With Me stayed
  instrumental for 103 s after Timeless. B's voice now opens at its next line, breath or phrase
  gap, waits at most 2 s past the drop for its planned start, and never more than 6 s for a
  pause (then it fades in). Across 104 planned transitions no singing stays muted over 8 s.
- **Soft songs get smooth moves.** A song is soft if its genre tag says so (chill, ballad, slow,
  acoustic, lo-fi and similar) or if it sounds soft: drums 10 dB under its loudness, little
  sub-bass (so trap with 808s is not soft), under 140 BPM. 12 of 179 songs sound soft (Don't
  Speak, Creep, No Surprises, Radiohead...). Sun is chill by vibe, not by sound: tag it. For a soft
  pair, rolls, rewinds, lyric loops, back and forth and cuts lose points, and the planner keeps
  looking for a smooth move, ending in a plain fade before it uses a club trick.
- **Lyric loop picked less:** its score went from 7.5 to 5 (normal), 8.5 to 6 (hype), 4.5 to 3 (chill).
- **Votes fixed for the next start:** the app's command allowlist did not include the vote.
- **Staged, applied at the next restart** (in the scratchpad, compile-checked): the SPEED slider on
  the FX pad (the whole set glides to it, pitch and tempo together; reverb comes in under 1x),
  "Save as playlist" next to Reset decks, and the import of the set that was playing at 10:58
  (saved by the engine to `%LOCALAPPDATA%\MyDJ\saved_sets`) as a playlist.
