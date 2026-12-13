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
checks did not run: the test runner stopped the render half of the evaluation because the PC was low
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

## 17. Smoother moves, a judge, remix moments, pads (v13, 2026-12-08)

Your brief: transitions feel "pretty direct, rough"; keep them heavy but smooth; learn new moves;
play with songs while they run; volume and output on the deck; launch pads; livelier hands; a
spectrum; and someone to tell you whether a mix is good.

**The judge** (`src/mydj/judge.py`). It listens to a rendered transition and scores it 0 to 100,
A to F, with one plain sentence: level sags (dead air), the music stopping dead, no bass, both
basslines at once, beats that flam, two voices at once, clicks, the room losing energy, and an
abrupt switch (the whole sound changing at once, against how much the song itself changes at its
own bar lines). In the app, every transition gets judged as soon as both songs are rendered; the
grade and sentence show under the thumbs. Verdicts are kept in `%LOCALAPPDATA%\MyDJ\judge.jsonl`.

**Training** (`tools/train.py`). MyDJ mixes random pairs from your library, the judge scores
each one, and the planner reads the scores back: a move that keeps scoring low is picked less
(at most 1.5 points, less than a thumb), and a pair that went badly with a move avoids it.
`--force <move>` tests one move on many pairs, `--wav <folder>` keeps what the judge heard.
Run it overnight to train: `.venv/Scripts/python.exe tools/train.py --n 200` (not `uv run`, which would re-sync the hand-installed packages).

**Smooth in, smooth out** (`SMOOTH` in livemix.py). B still lands full on the one. What changed:
- tail: the loop that ends on B's drop rings on as a short reverb, high-passed so B's kick
  stays clean (rolls, rewinds, bends, lyric loops);
- swell: where the trick already runs at B's tempo (bend, a roll into a related tempo), B's last
  beats before its drop rise in underneath, bass held back for the one;
- riser: where it does not (rewind, roll at A's tempo, cuts), a noise sweep builds into the drop,
  at most every other transition.

**New moves.** *A cappella drop:* A's beat thins out under its last sung bar (half a bar on slow
songs), the voice carries over a rising sweep, and B lands on the one. *Drum bridge:* A strips to
its drums, B's drums take over, B opens on the one. It is built but **switched off**: in tests
its two drum kits flammed (up to 750 ms) and sparse intro drums left holes.

**Remix moments** (`src/mydj/remix.py`). While a song plays on its own, MyDJ plays with it right
before its own hooks: the beat drops out under the voice, a drum break, a beat roll, or a filter
build, each landing back full on the one. Chill gets one filter build per song, normal two
moments, hype three. Never within 8 bars of a transition, never on a fader a transition uses.

**Deck.** Master volume (Up and Down keys), mute and the output device are in the mixer. A
16-pad launchpad (keys 1-4, Q-R, A-F, Z-V): stutters, echo throw, sweeps, wash, one- and two-bar
builds that land on the bar line, break, tape slow, scratches, gate, clear. It shows what the AI
is doing when it plays a remix moment. A live spectrum of the output (24 bands, from the player)
sits under "Why this move". The hands now move their fingers: the index finger presses, fingers
pinch knobs, two fingers ride faders, resting hands keep time with the beat, and they reach for
the pads during remix moments.

**What the judge measured** (40 random pairs, seed 11, the same judge on both engines):

| | Old engine | v13 |
|---|---|---|
| Average, all 40 | 84.3 | 83.5 |
| Average, the 33 pairs that kept the same move | 84.7 | 85.8 |
| F grades | 4 | 4 |

The smoothing helps a little where the move stays the same (a bend 61 to 73, a rewind 65 to 76,
the worst lyric loop 1 to 24). The overall number dropped because the a cappella drop sometimes
replaced a better move; its score was lowered after this run, and the judge's memory now steers
it away from pairs where it scored low. Remix moments: 15 placed on real songs, no dead air after
the fix (worst -22 dB with a faint beat under the voice); the few sharp edges measured were the
songs' own (the same with remix moments off).

**Open:** the lyric loop from Bubblegum Bitch (Slowed) into Let It Happen still leaves a hole in
training (it plans differently when forced, so it was not tracked down). The drum bridge is off.
None of this has been listened to by a person.

## 18. Night run: the move model (2026-12-09, 00:41 to 07:00, unattended)

You asked for the best DJ model I could build overnight. What it is now: the hand-written
planner still decides which moves are allowed on a pair; a learned model, trained on about 1,450
judged transitions from your library, tips the choice between them toward what sounds best.

**How it learned** (`tools/explore.py`, `tools/fit_model.py`, `src/mydj/movemodel.py`). For 540
random pairs of your songs, MyDJ rendered the move it would pick plus up to four other moves that
fit, and the judge scored each one (1,458 renders). A gradient-boosted tree model learned to
predict the judge's score from 31 numbers about the pair and the move: tempos and key distance,
how loud, how sung, how much drum and bass each side has around the cut, where B lands, the move
and its length. Checked by cross-validation where a pair is never in both the training and the
test half: its error is 10.5 points against 13.0 for "the move's average". On held-out pairs
where several moves were judged, the planner alone picked moves that scored 83.7 on average; the
model's pick scored 90.0 (the best move available: 94.5). What matters most to it: the move, then
A's bass and drums in its last bars, and how loud A was before the cut.

In the planner, each candidate's score moves by 0.25 points per point the model expects above or
below the other candidates (at most 4). The weight was chosen on a separate set of 40 pairs
(seed 33), then confirmed on the fixed benchmark (seed 11). The model lives in
`%LOCALAPPDATA%\MyDJ\move_model.pkl`; without it, the planner works as before.

**Fades fixed.** Fades caused most F grades. Two causes: B landing on a quiet intro bar (A now
carries on under it, beat only, until B gets loud), and fades where B enters filtered while A had
already faded (A now holds and fades over the last 30% of the fade).

**A cappella drop turned down** (chill off, normal 0.5, hype 2.0): it averaged 66 over 45 tries.

**Numbers** (40 fixed pairs, seed 11, same judge throughout):

| | Mean | F grades | Worst |
|---|---|---|---|
| Start of the night | 83.5 | 4 | 24 |
| Fade fix | 87.0 | 1 | 24 |
| + fade holes, a cappella down | 88.3 | 1 | 24 |
| + move model v1 | 93.7 | 0 | 65 |
| + move model v2 (more data) | 93.9 | 0 | 65 |

On the separate validation pairs (seed 33): 83.6 without the model, 89.8 with v2, F 4 to 1.

**Tried and not kept:** a third training round (1,641 rows) gave model v3, which scored 89.6 and
93.8 against v2's 89.8 and 93.9, so v2 stays live; the extra rows are kept for the next fit. And
the smoothing settings. No risers and longer echo tails scored a little
higher on the validation pairs (90.8 against 89.8) but not on the benchmark (93.8 against 93.9),
so they were reverted. Worth a listen: the judge mildly prefers no risers.

**Honest limits.** All of this is the judge's opinion, not an ear; the next listen is the real
test. The model knows these 99 songs; a new song is described by the same numbers, but it has
not been tested on songs outside the library. 2 of the 40 benchmark pairs were also in the
training data. Not done: new moves from the research (per-band crossfades, learned EQ curves as
in DJtransGAN, arXiv 2110.06525), and the lyric loop Bubblegum Bitch (Slowed) -> Let It Happen
(it now scores 80, picked differently, but the cause was not found).

To keep training: `.venv/Scripts/python.exe tools/explore.py --minutes 120`, then
`.venv/Scripts/python.exe tools/fit_model.py --save`. The log of the night is in
`%LOCALAPPDATA%\MyDJ\night\NIGHT-LOG.md`.

## 19. Night run 2: a DJ's ear for songs (2026-12-11, 01:01 to about 03:30, unattended)

You asked for structure awareness, no rewind, more and gentler transitions, automatic genres,
real tempo and key matching, back and forth only on perfect pairs, a focus button on the Deck,
and hard training. What changed:

**Song structure** (`src/mydj/structure.py`). Every bar gets a label: intro, verse, pre (the
build), chorus, drop, breakdown, bridge, outro, from what MyDJ already knows about the song
(energy, bass, the beat without the voice, singing, repeated hooks). A phrase grid (8 bars) is
fitted to the song. The planner now uses it: A leaves on a phrase line at the end of a section,
never from inside its fade-out (a near veto) and not in the middle of a build; B lands on a chorus,
drop or verse start, never on its outro or on a bar with a hole in it; long intros are skipped.
Loops only take bars that are steady and full (never a fading outro, never a single boom hit).
Remix moments now go into the run-up to a chorus or a drop.

**Rewind is gone**: the move, its scores, the model, the explorer and the app's move names.

**Tempo and key fit** (`src/mydj/compat.py`). Half and double time count. Keys follow the
Camelot rules (same, relative, one step, the +2 energy boost; a clash otherwise). A pair is
perfect (tempo within 4% and keys that fit), good (within 8%, no clash) or poor. Perfect pairs
get the showpieces (back and forth, mashups, long bass swaps); poor pairs get no loops and no
layering, only soft moves, roll drops and bends. Back and forth needs a perfect pair on a phrase.

**New moves.** *Ease*: A eases down over a bar or two as its line ends, a low-pass closing in,
B's lead-in creeps in quietly under it and B eases up from the one. *Filter out*: A's low end
drains away under a rising high-pass while its highs stay bright, and B drops in on the one.
*Bass swap*: on perfect pairs, a phrase-long blend where the basslines swap on the one.
Ease and filter out share one ration with the fade, so a set does not repeat them. Length
follows the genre: club music gets long blends, rap, pop folk and pop change quickly.

**Automatic genres** (`src/mydj/genre.py`, `tools/learn_genres.py`). None of your files carry a
genre tag, so MyDJ hears it: the sung language (Whisper on the vocal stem, or the title's
script), rap against singing (how tonal the voice is), the kick on the beat, brightness. Labels:
Bulgarian rap, Pop folk, Turkish rap, Turkish pop, Greek, Hip hop, Dance, Rock, Chill, Pop. A
genre you set yourself always wins. Genres group the set order and the transition choice.

**Focus on the Deck.** A picker in the UP NEXT card: a vibe (sad, chill, groove, hype) or a
genre, with how many songs fit. The songs that fit play next, the rest wait at the end; the
playing song and the next one never change. "Any vibe" switches it off.

**Training.** 2,093 judged renders (the old rows converted, plus 658 new ones) train move model
v2, which now also sees the fit, the key relation, the genres and the structure at the exit and
the landing. On held-out pairs its pick scores 87.8 against 83.9 for the rules alone.

**Numbers** (205 songs, same judge, 40 fixed pairs each; seed 33 was used for tuning, seed 11
was only run to confirm):

| | Seed 11 mean | F | Seed 33 mean | F |
|---|---|---|---|---|
| Before tonight (v13 + move model v1) | 85.9 | 3 | 82.2 | 5 |
| Tonight, rules only | | | 85.0 | 2 |
| Tonight, with move model v2 | 90.3 | 2 | 87.6 | 3 |

Planned without rendering, 60 transitions in 12 ordered sets (`tools/dj_audit.py --seed 5`),
per 100 transitions, before and after: loops on a bad bar 13.3 to 0, leaving from inside a
fade-out 13.3 to 0, a fancy move on a pair that does not fit 23.3 to 0, back and forth on a pair
that is not perfect 3.3 to 0, off the phrase grid 68.3 to 35.0, fades 5.0 to 1.7.

**Tried and not kept.** Filter out with a deep level dip (77.8 forced, against 92.5 after the
retune). Filter out scored above ease (it took 24 of 40 pairs and the seed 33 mean fell to
85.9). A key-confidence cutoff of 0.35: every key in the library came out "unknown"; this
analyser's confidence is the gap to the runner-up key (median 0.106), so the cutoff is 0.03.

**Honest limits.**
- About 70% of random pairs in this library do not fit (tempo more than 8% apart or keys that
  clash), so the soft moves (ease and filter out) carry most of those: in the listening pack
  they are 19 of 30 transitions. Lyric loops and mashups only appear on pairs that fit, which
  is what you asked for, but it means fewer of them in mixed sets. Ordering by fit helps; a
  playlist of one genre gets more showpieces.
- The structure labels are a heuristic (no trained section model is installed), and the judge
  does not hear structure: the structure rules are checked by the audit, not by the score.
- Genre detection is weakest for Dance (4 songs found) and for songs without a voice.
- When a rapper runs right into the outro, the only exit that does not cut a word can be inside
  the fade (Stay With Me in the benchmark). MyDJ chooses not cutting the lyric.
- The focus picker was type-checked and built, and the engine side was tested offline; it was
  not clicked in the running app.

## 20. Shorter plays, deck files, self-update (0.3.0, 2026-12-11)

After the night 2 listen: "very good, but most transitions are meh, a few are WOW", and "full
song after full song ain't right, DJs jump when the parts match".

- **Plays end after the hook, not at the outro.** Each mood has a hook count: hype leaves after
  the first chorus, normal after the second, chill still plays the song out. A song never leaves
  before its best hook has played once. Audit, 60 transitions per mood: play per song normal
  165 s to 129 s, hype 156 s to 97 s.
- **Match jumps.** A chorus straight into the next chorus or drop, a verse into a verse on a
  4-bar line, when the pair fits. From 0 to about 10 per 100 transitions.
- **Slower soft exits.** Ease and filter out are 2 bars at least, 4 on chill and club songs; hype
  blends and fades are longer. The ease holds A's level to its last beats instead of dimming it
  from the start. No soft exit out of a bar with a stop in it or a dip just before it.
- **Showpiece due.** After two soft exits in a row the showy moves get a lift. Measured: when a
  soft move wins, the best showpiece is a median 7 points behind, so forcing more would add
  mistakes.
- **Fit fix.** A pair the engine will not hold in tempo (each beat on its own) now counts as a
  poor fit, whatever the numbers say: a lyric loop from 68 into 128 BPM flammed by 310 ms.
- **Model retrained** with 454 judged filter out and ease transitions (2547 rows in all). On
  pairs with several judged moves the model's pick scores 89.1 against the planner's 85.4.
  Benchmarks, 40 pairs each: seed 33 89.3 with 2 F (was 4 F), held-out seed 11 90.4 with 2 F
  (was 90.0 with 4 F).
- **Deck files.** Export the deck or a playlist as one .mydjdeck (zip): the songs, their
  analysis and stems, keyed by the audio fingerprint, so another PC plays them without learning
  them again. Import only reads known names, never writes outside its folders, caps sizes and
  keeps what is already there. Tested with a hostile file (path climbing names): nothing escaped.
- **Self-update.** On start the app asks GitHub for the latest release. When it carries the
  installer and a .sha256 next to it, the engine downloads the installer from this repo's
  releases only and checks the hash; the app runs it (`/P /UPDATE /R`) once nothing plays and no
  set is on the decks, then MyDJ opens again. Not signed with an updater key yet: the trust is
  the same as downloading the installer from the release page by hand.

## 21. Lighter (0.3.1, 2026-12-11)

"It should work on more or less powerful PCs without any lag."

- **Engine memory 799 MB to 156 MB idle.** numpy and scipy each load their own OpenBLAS, which
  reserves a buffer per CPU thread on import (about 780 MB on 12 cores). Capped at 2 threads in
  mydj/__init__.py: the 8-transition benchmark scored the same (88.1) and ran in 38 s instead of 42.
- **PyTorch never loads in the engine.** Stem separation and beat tracking both run in the AI
  helper (gpu.py), on the graphics card when there is one, else the CPU; it quits after 90 s idle.
  `gpu_ok()` used to import torch in the engine just to ask about CUDA. The helper's beats match the
  in-process ones exactly.
- **Deck UI 111% to about 43% of a core while playing.** The overview waveforms redrew the whole
  song 30 times a second (now drawn once and copied), the bar lookup started from the top of the
  set every frame (binary search), the timeline was a deep reactive proxy (now raw state), and the
  hands measured control positions every frame, forcing a layout (now cached).
- **Visuals setting (Auto, Full, Light).** Light runs the deck at half rate without the animated
  hands and spectrum. Auto switches to it when a quarter of the frames come late. With the CPU
  throttled 12 times: Full 21 fps with 55% of frames late, Light 53 fps.

## 22. Learning from real DJ mixes (2026-12-12)

Ozan: "it got repetitive" (the same loops and eases), and key, tempo and mood must always count
when MyDJ orders a set. tools/mixlearn learns from real DJ mixes; src/mydj/djprior.py uses it.

- **Mixes.** YouTube now refuses downloads without a signed-in session, so the sources are
  Mixcloud (its public search API, DJs' own genre tags) and SoundCloud mixes with timestamped
  tracklists. 166 mixes found across 15 genres, vetted by title; 129 measured (the rest were
  region-locked or broken uploads). Each download is decoded, measured and deleted at once: only
  numbers are kept (%LOCALAPPDATA%\MyDJ\mixlearn\mixes).
- **What is measured.** Track boundaries (tracklists where given, otherwise a timbre and harmony
  novelty curve), every track's played tempo (beat_this, as for songs) and key (keys.detect_key),
  and every handover's overlap, EQ shape (bass dip, high-pass, low-pass, fade), loops and energy
  step. 3,568 tracks, 2,932 handovers.
- **What was learned** (src/mydj/data/dj_priors.json):
  - Which track a DJ plays next: a logistic model on tempo gap, key relation and energy step,
    trained on the real next track against the other tracks of the same set. On held-out mixes
    the real next track is in its top 3 40.8% of the time, against 11.3% by chance. Tempo gap is
    the strongest signal, then same key (+0.97); clashes count against.
  - Per genre family: rap and folk DJs play a track about 90 s, pop 100 s, club 156 s; overlaps are
    12 to 14 s; about half of handovers are blends, a quarter cuts or drops.
- **Running order.** Every pair now pays for a key clash and for a tempo gap (djprior.harmonic_cost,
  weight HARMONIC_W 5), and gains the learned "a DJ plays this next" log-odds (LEARNED_W 2). Sets
  over 13 songs used planner.order_set (tempo and key only, no mood); they now use _order_big, a
  greedy start and 2-opt on the full cost including the mood's energy shape.
- **Moves.** djprior.nudge_moves lifts the kinds of handover a set is short of against what real
  DJs of the genre use; soft exits aim at 20% at most (real club DJs exit softly a third of the
  time, but Ozan's ears win) and are pushed down above it. djprior.pick draws among near ties
  (within 0.6 points), seeded by the pair and its place, never the previous move by chance.
- **Probe** (tools/mixlearn/probe.py, 12 sets of 12 and 16 songs from the library, normal and
  hype, nothing rendered): key clashes next to each other 52.6% -> 32.7%, tempo jumps over 8%
  55.8% -> 38.5%, different moves per set 6.9 -> 7.5, most used move 28.5% -> 25.9%, soft handovers 35.9% -> 35.3%. The best
  order possible for key and tempo alone would be about 22% bad steps.
- **Limits.** Tempo and key are the played ones (a DJ may pitch a track a few percent).
  Boundaries without a tracklist are a guess. The kind of handover is read from mixed audio, so
  loops and quick drum moves are surely undercounted. Nothing was played or listened to.
- **Fine-tune, same evening.** tools/mixlearn/why_moves.py showed every ease, roll drop and
  filter out win was on a "poor" pair (60% of pairs in random library sets), where only those
  moves are allowed. The mixes say what DJs do there: a short EQ swap (about 12 s, basslines
  trading places) is their most common move on clashing pairs, 37 to 48% by genre. So a pair held
  back only by its keys, tempos within 4%, now gets a 4-bar blend or filter swap (compat.SHORT_EQ)
  at -1 instead of being banned. The tempo cost in the running order is steeper (8% gap 2 points,
  12% and over 4). Final probe: different moves per set 7.7, most used move 25.3%, soft handovers
  34.0%, filter swaps 6 -> 14, key clashes 36.5%, tempo jumps 35.9%. Judge on 20 held-out pairs
  (seed 11): 91.5 before, 91.7 after, same grades. Listening pack: mixes/mixlearn-2026-12-12.

## 23. Ten new moves (2026-12-13)

Ozan after the mix training: "it feels the same". The training only re-weighted the moves MyDJ
already had, and on pairs too far apart in tempo (most of a mixed library) only ease, filter out
and roll drop were allowed, so they took turns. src/mydj/djmoves.py adds ten moves, each for a
situation the mined mixes show DJs handling differently:

- No shared beat (any tempo): drop_swap (A builds into its own drop, B's drop hits instead),
  vocal_throw (A's last word into a ping-pong echo, B lands under it), reverse_in (B's first hit
  reversed through a reverb swells into B's drop), stutter_in (B's first beat stutters 1, 1/2, 1/4
  at B's tempo, filter opening), gate_chop (A's last bar chopped by a 16-step gate), scratch_out
  (A's last word scratched over its last bar), freeze_wash (A blooms into a long reverb, B rises
  under it; chill).
- Shared beat, same tempo only: ride (A glides up to 9% to B's tempo over up to 22 s, then a real
  blend: pairs 4 to 9% apart used to get an ease), double_drop (both drops together, bass swapped
  halfway), juggle (the last two bars cut between A and B beat by beat).
- render.py: Platter kinds "throw" and "reverse", echo kind "freeze". movemodel no longer scores
  moves it was never trained on. Scores per mood in mood.py; soft songs avoid the hard ones.
- Checked with tools/mixlearn/move_pack.py (forces each move onto random library pairs where the
  planner allows it, renders, runs the judge). After fixes (gate shallower and open into the drop,
  shared-beat moves same tempo only, drop swap keeps some bass, juggle needs a beat-led B lead-in,
  double drop keeps one voice): drop swap 97.5, echo throw 88, reverse swell 93, stutter in 95,
  gate chop 92.5, scratch out 94, reverb freeze 93, tempo ride 93, double drop 100, beat juggle 93.
  Pack: mixes/moves-2026-12-13. Not yet measured: how often each move wins in full sets (the
  probe was stopped for low memory).

**After Ozan's listen (same day):** drop swap "just a cut", echo throw "a cut unless perfect",
reverse swell "sounds like a train", freeze "pretty but a cut"; stutter in fun in places (bad outro,
cool intro); gate chop fun but a hard cut; scratch out usable; ride good when BPM and key match;
double drop "ACTUALLY PRETTY SMOOTH" (Shimarik into Still D.R.E.). Changes: drop swap and reverse
swell off; echo throw only on a real hit at a section end; freeze rare, chill only; stutter in only
at a section end into a real hit, A eases out instead of stopping; gate chop becomes a gate swap
when the beats lock (B plays in the gaps), the plain chop stays rare; ride only for keys that sit
together, never over a quiet bar or B's pre-drop stop; double drop scores up, lands on any strong
section of B, and a tempo ride can line one up. Judge after: stutter in 91.5, gate chop 97,
double drop 90.5, ride 82. Pack: mixes/moves-2026-12-13b.

**Listen 2 and what the mixes really say (same day):** Ozan: stutter and gate pairs "not logical",
ride beatmatch not exact, double drop "ACTUALLY DAYUMMM", one double drop entered harsh (wants a
0.5 to 1 s fade-in); "from all of these DJ mixes you cannot just find these transitions". The mined
handovers agree: bass swap 40% (about 18 s), cut 23%, ease 20%, filter out 8%, drop swap 4%,
blends 3.5%, loops or effects 0.2%; 91% within 4% tempo. So: stutter in only out of A's outro or a
breakdown; gate chop only as the gate swap; the five effect moves share one ration (one in six
handovers); a ride needs tight grids (1%) and ends in an 8-bar bass swap where it fits; double drop
fades B's run-up in under A. move_pack now pairs songs the way the running order would (same
family, best six by the order's cost, no duplicate titles). Judge: double drop 95, ride 92, gate
swap 96. Pack: mixes/moves-2026-12-13c.

**Listen 3 and the split (same day):** gate swap "holy moly", ride good, double drop 2 and 3 good,
1 bad (Where Is My Mind's guitar section into chill hip hop). Double drop now needs a bass and a
beat on both sides (bar_bass_db >= -10, no quiet bar), no genre switch, no loose grid: judge 98.8.
With Ozan's OK, livemix.junction splits a gap up to SPLIT_MAX (8%) between the two songs (A moves
sqrt of the gap, B the rest) and B drifts home over B_DRIFT_S (30 s) after A is gone; before, only
A moved and only pairs within 4% locked. On random 4 to 8% pairs the planner's own choice scores
96 (roll drop 5, drums in 2, ease 1 of 8); bass swap and blend forced onto such pairs score 80 and
84 (no bass for seconds where B's lead-in is soft). Pack: mixes/moves-2026-12-13d.

**Listen 4 and full sets (same day):** double drop needs one vibe (no soft song next to a loud one)
and drops within 3 dB; bass swap needs bass on both sides and one vibe; blend base up (normal 5.0,
hype 3.5: "blends were good everywhere"). Ease: lower base in every mood, +1.5 on pairs that do
not match, -2.5 on perfect and -1.5 on good pairs ("ease can be in non matching songs"). Effect
moves at most one in 12 handovers. More transitions: normal leaves after the first big chorus
(hooks_before_exit 1), min play 60 s, exit_slope 0.12 -> 0.2. Probe, normal, 4 sets of 12/16:
play length p50 117 -> 107 s (p25 91 -> 79; real DJs 88 to 102), 9.2 moves per set, top move
21%, soft 27%, ease 8 of 52. Set pack: mixes/sets-2026-12-13.
