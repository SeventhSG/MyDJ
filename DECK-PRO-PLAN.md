# Pro deck plan (2026-12-15)

Wishlist from Ozan, aiming at a Pioneer / VirtualDJ style deck and a model that uses it.

## Done this session (not listened to yet)

- **Key matching in the set order:** `pair_cost` in `src/mydj/planner.py` now charges
  6 points per wheel step past 2, on top of the old 2 per step past 1. Before, a full clash
  cost about as much as a 6% tempo stretch, so tempo always won.
  - Still to check: whether the live path (`livemix.py:226`, `planner_vocal.py`, `tricks.py`)
    orders or picks moves with its own weights. Score seed 11 and seed 33 before and after.
- **Deck key readout:** coloured dot per Camelot number and a tooltip listing the keys that
  mix cleanly (same number, one step either way, relative major or minor, +2 for an energy lift).
  svelte-check: 0 errors.

## Still to build

1. **Circle of fifths in the model, not just the order**
   - Key shift: when two tracks are 1 to 2 steps apart, pitch one by up to +-1 semitone
     (reuse the engine's existing stretch path) to land on a compatible key. Penalise shifts on vocals.
   - Use key distance in move choice: a clash gets a short cut, echo out or a drop swap, never
     a long blend. A clean match earns long blends and acapella overlays.
   - Show the wheel on the deck with both tracks marked and the step count between them.

2. **Coloured waveform (FL / rekordbox style)**
   - Analysis: per bar slice, store low, mid and high band energy (for example 0-200 Hz,
     200 Hz-2 kHz, 2 kHz+), plus RMS and peak. Save alongside the analysis cache.
   - Draw: colour each column by band mix (bass red, mids green or amber, highs blue),
     height by RMS, so drops and bass entries stand out at a glance.
   - Feed the same data to the planner: a "power curve" per track; jump points and drops
     land where low-band energy rises.

3. **Peak and power learning**
   - Detect the peak sections (highest sustained bass plus RMS) and the build-ups that lead
     into them. Rank them per track so the set plays the best hook and lands transitions on
     peaks. Fits with the existing structure work (night 2 branch, big drops).

4. **Parametric EQ, per band**
   - Today the EQ is fixed low, mid, high. Add per-band centre frequency, gain and Q,
     with a sweepable mid (roughly 200 Hz to 5 kHz) like a Pioneer DJM's.
   - Teach the model which part to cut: kick vs bassline in the lows, vocal presence
     (about 1-4 kHz) in the mids, hats and air in the highs. Train from the DJ-mix data in
     tools/mixlearn by estimating the EQ curve each real DJ used during their blends.

5. **Tempo display while playing**
   - Show the live BPM drifting up or down during a stretch or tempo ride, with a small
     arrow and the target BPM, and tint the waveform by the coloured map from item 2.

6. **Beat grid and phrase lines on the waveform**
   - Draw beat lines, a heavier bar line every 4 beats and phrase markers every 16 or 32
     bars, on both decks in sync, so you can see the two grids lining up in a mix.
   - Mark the planned mix in and mix out points and the matched sections between A and B.
   - Optional teaching overlay: highlight where the grids drift and how the engine fixed it.

7. **VirtualDJ logic to borrow** (look at virtualdj.com, not copy)
   - Two decks plus a mixer view, sync button, key lock, hot cues, loops, the coloured
     waveforms stacked one above the other, and automix with a chosen blend length.

## Order suggestion

2 and 6 first (the data feeds everything), then 1, 3, 4, 5. Listen after each step.

## Handoff state (end of 2026-12-15 session)

Uncommitted, untested by ear, svelte-check 0 errors, Python modules import cleanly:

- `src/mydj/planner.py` `pair_cost`: extra 6 per Camelot step past 2 (key clashes now matter in set order).
- `src/mydj/livemix.py`, just before `if wait > 2 * 4 * beatB:`: for blend, ride, trade, bass_swap
  and mashup, key bonus/penalty scaled by blend length (`span = min(L,16)/8`): +0.5*span when
  kd <= 1, -0.75*(kd-2)*span when kd >= 3. Not scored yet.
- `app/src/lib/views/Deck.svelte`: Camelot colour dot plus a compatible-keys tooltip on the KEY readout.
- `app/src/lib/ui/Wave.svelte`: accent phrase line every 16 bars (counted from the grid's first
  beat, NOT from the song's real sections, so it can be off), and the bass core turns orange to
  red when bass energy is above 0.55. Not looked at on screen yet.

Not done: judge scores (needs the music folders as input to `tools/eval_engine.py`), screenshot
of the new waveform, and plan items 1 to 7 above beyond these first steps.

### Later the same session
- `Wave.svelte`: phrase lines now come from the deck's real `sections` (set time, from
  `serve.py deck_shape`); the every-16-bars count is only a fallback for songs without sections.
- `Wave.svelte`: Ozan said the wave bars look the same height everywhere. Cause: `serve.py _lvl`
  maps dB linearly with a -30 dB floor, so a mastered song sits at 0.8-1 nearly everywhere.
  Fix (drawing only, engine numbers unchanged): height uses `v ** 2.4`. The bass heat colour still
  uses the raw value. Check on screen; if still flat, normalise per song (map the song's own
  quietest to loudest bar onto 0..1) or raise the exponent.

### Fine waveform (later the same session)
Ozan's reference: a dense pro-deck wave (thin solid columns, real amplitude so quiet parts look
small, warm cream with peach where bass leads and teal where highs lead, no soft outer "aura").
Screenshot of the reference: `C:\Users\gamin\Downloads\Screenshot 2026-12-15 230451.png`.

- NEW `src/mydj/finewave.py`: measures each song at about 43 points a second (11025 Hz, hop 256):
  linear amplitude against the song's 99.5th percentile, plus low (<200 Hz), mid, high (>2 kHz)
  energy shares. Background thread (1 worker, ~3 s a song), cached as
  `%LOCALAPPDATA%\MyDJ\analysis\<fingerprint>.wave2.npy`. 30 songs measured at handoff.
- `serve.py`: `deck_shape` adds `"fine"` rows `[set time, amp, low, mid, high]` (empty until
  measured); new command `set.fine {have: [deck indices]}` returns rows that are ready.
- `app/src/lib/state.svelte.ts`: polls `set.fine` every 4 s until every deck has its fine wave.
- `app/src/lib/ui/Wave.svelte`: with fine data it draws only solid 1-device-pixel columns (old layers
  off), a 1-2-3-2-1 smooth over neighbours, height `amp ** 2.2`, colour cream to peach when low
  share > 0.62, to teal when high share > 0.18. Without fine data it falls back to the per-bar
  layers, now in the same warm palette (no red), scaled per song between its quietest and loudest
  bar, with PEAK and LOW markers.
- Ozan's last word: "still aint perfect". Verified by screenshot: mostly cream, heights move.

Next for the wave:
1. Compare side by side with the reference and tune `amp ** 2.2`, the smoothing kernel and the
   colour thresholds. The reference has more height variation and thinner, crisper columns.
2. Payload size: a 4-minute song is about 10k rows; consider sending fine rows only near the
   playhead, or a binary format, if the UI stutters.
3. Overview mode (small strip under each deck) still uses the same code: check it reads well.
4. Use the fine data in the planner: transient and bass entries as jump and drop points (plan item 3).

## Project review and implementation plan

Follow the sequence below for implementation. The earlier sections record the wishlist and the handoff.

### First implementation from Step Three

- Phil Morse's *Rock the Dancefloor*, printed pp. 111-122 and 130-137, describes aligning tempo, beats and phrases, then transferring the lows when the incoming track can carry them. MyDJ now favors a measured low-end arrival during an already valid overlap and gives a small preference to plain beatmixes that start on aligned section and phrase lines. A clear arrival needs two stronger incoming bars and continuing outgoing bass. The measurement combines kick and bass energy. Flat or uncertain material keeps the existing swap timing. The learned score continues to run alongside these planner rules.
- The engine sends mapped beats and bar starts to the deck. Both waveforms show the same marker for the actual low-EQ handover, and **Why this move** gives its time and a seek control.
- Run `.venv/Scripts/python.exe tools/test_livemix_bass_swap.py -v` for the offline regression. It checks the incoming downbeat, the complementary EQ ramps and the deck marker across half-time, normal-time and double-time blends, with separate cases for weak evidence.

### Deck timing and waveform update

- The rhythm view stacks A and B on one set-time ruler. It shows incoming and outgoing transition boundaries, the bass swap and measured beat offset during a comparable-tempo overlap. The waveform accepts arrow keys for beat seeking and Shift+Arrow for bar seeking.
- The BPM readout uses the current mapped beat interval and the master output speed reported by Rust. The source BPM is available on hover. The small arrow shows the near-term tempo.
- Soundboard beat and bar snap and Launchpad builds use the audible deck's mapped grid and current output speed. Performance controls follow the live playhead while a waveform preview is open.
- Detailed waves are requested for visible decks. The initial plan carries the bar overview. Detail uses stereo power and short-window peaks to retain bass and attacks, even when the channels cancel in a mono sum. The display scales bass and treble accents against the track.
- The key wheel compares A and B and shows a compatible one-semitone option for confident, otherwise incompatible pairs. This is a pitch suggestion. Applying separate key shifts and per-deck parametric EQ still require audio-engine work.
- The transition planner gives a bounded bonus to a landing when both the level and the low end lift and then hold for two bars. The existing beat, vocal and fade checks still apply.

### How the app works today

- Python analyzes the library and caches beats, downbeats, key and confidence, loudness, sections, stems and vocal cues. The live planner chooses an order, ranks transition candidates, then schedules the selected moves and automation. The move model, DJ priors and ratings already inform this pipeline.
- Python renders the two decks into a mixed stereo stream. Rust buffers it, runs output FX and master varispeed, and reports the position of consumed audio. Svelte draws two decks and their automation from the plan on that shared clock. A and B have visual identities, but independent live audio controls need a change to the playback path.
- The original fine-wave handoff added cached 43 Hz samples, an overview fallback, section markers and a key tooltip. In the bundled demo, a mapped bar is as far as 1.73 s from the nearest bar drawn by the original fixed grid. One median-length cached wave had 8,309 frames and occupied about 268 KB as compact JSON with timestamps. The original bass and highs thresholds were exceeded by 88.4% and 1.0% of its frames respectively. These measurements informed the mapped grid, visible-deck loading and track-relative waveform colors.
- The live app uses `livemix.plan_order` and `livemix.plan_move`. The handoff's `planner.pair_cost` change affects the simpler planner. Test live order and live move selection directly before adding more harmonic weights.
- The reference waveform uses a narrow purple-brown field, a continuous cream silhouette and occasional peach and teal. Its quiet sections and sharp attacks are legible at a glance. In the saved MyDJ deck screenshot, large platters dominate and the mixer separates the two waveforms. Put the aligned waves above the decks across the full workspace, keep a compact mixer and per-track seek strips, and use the space from smaller platters to make the handover legible. Give bars, phrases and handovers distinct line weights or labels that remain distinguishable without color.

### 1. Put beats, bars, phrases and BPM on the rendered timeline

- Start in `serve.py`, `render.Deck`, `engine.ts`, `board.ts` and `Wave.svelte`. Map analyzed beat and downbeat timestamps through the same anchors used for rendering. Preserve source bar numbers and expose real section starts, planned mix-in, handover and mix-out as distinct points. Mark a deck that starts inside an existing section without inventing a new section start.
- Stack A and B with a shared ruler, zoom and playhead. Draw thin beat ticks, stronger downbeat lines, and labeled phrase or section markers when known. Show when the planner matches a downbeat versus when it deliberately uses a cut or an unsynced handover. Add a phase offset readout over valid overlaps and make the transition explanation describe the actual correction. Keep time-based seeking and provide a keyboard path.
- Show source BPM, effective BPM and the planned target. Calculate effective BPM from local mapped beat intervals and Rust's actual master speed during a glide. The FX quantizer needs durations in the clock domain each effect uses. Show a separate state for loops, scratches and low-confidence grids.
- Verify against a fixed tempo, a tempo ramp, a half/double-time pair, an irregular grid and a seek across a handover. Compare rendered onset residuals and visual marker positions around both sides of the overlap.

### 2. Finish the waveform and share the analysis with the planner

- Version the fine-wave cache. Measure short-time peak and RMS for the silhouette and low, mid and high energy for color. Compare stereo channel power to the current mono measurement on phase-heavy material. Preserve absolute low energy and onset strength alongside per-track display normalization. Keep early loading and legacy analysis as fallbacks.
- At overview scale, aggregate peaks per pixel and average color by energy. At detail scale, interpolate sparse screen coverage and retain narrow attacks. Keep cream for mixed content, peach or deeper warm bass color for strong low-end entries, and teal for treble. Evaluate the reference side by side on bass-heavy, thin, quiet, and bright material at normal and high DPI.
- Return small overviews first and load detailed samples for active and next decks on demand. Key responses by plan revision and track identity so a request or focus reorder cannot attach data to the wrong deck. Track ready, pending and failed states, bound the memory cache, and keep large wave transfers out of the first-plan response. Measure plan payload size and frame time with a long queue.

### 3. Use sustained peaks and bass entries in transition planning

- Aggregate the same measurements into per-bar RMS, bass strength, bass rise, transient density and change from the previous phrase. Rank sustained peaks, builds and drops inside the existing structure and vocal context. A lone kick can mark an onset. A full-power section requires sustained evidence.
- Add these measurements to candidate scoring for exits, drops, jump points and bass swaps. Prefer a strong incoming landing and preserve the best played hook when the mood calls for it. Keep downbeat, vocal, fade-out and tempo safeguards ahead of energy preference. Show why a landing was chosen and keep candidates reproducible when the detailed waveform is still loading.
- Validate on labeled drop/build examples and with the existing judge and audit. Compare strong landings, early vocal cuts, vocal overlap and collisions in the low end.

### 4. Make harmonic matching actionable

- Share one key interpretation across order, move selection and UI. Show both tracks on a major/minor circle of fifths with Camelot labels, detected confidence, compatibility and effective key. Distinguish adjacent wheel positions from semitones.
- Compare unshifted and bounded plus or minus one semitone candidates using the transposed pitch class. Prefer zero shift when the pair already fits. Penalize exposed vocal shifts and suppress suggestions on uncertain keys. Use shorter overlaps for persistent clashes and allow long blends when harmonic, vocal and grid checks agree.
- Render pitch separately from tempo so key lock has an audible meaning. Apply the same pitch policy to any stems and loop sources heard together, and avoid key jumps at phrase edges. Verify pitch and beat timing with tones and rendered files; compare vocal artifacts in the listening review.

### 5. Add per-deck parametric EQ and teach useful cuts

- Keep fast low, mid and high controls in the mixer. Expand a band to show frequency, gain in dB, Q and a response curve. Start with low and high shelves and a bell for mids, with a controllable shape where needed. Display whether the automation or the user owns the current setting.
- Add frequency-aware automation to the Python render path first. Use the existing fixed-band envelopes for old plans. For responsive manual EQ, preserve independent deck signals through the Rust mix, with smoothed coefficient changes, headroom and the existing output limiter behavior. Measure the filter response, unity, clipping and transition clicks from rendered files.
- Rank conservative, explainable candidates such as clearing low mids for a vocal or moving bass weight between decks. Analyze frequency and stems before labeling content as kick, bassline, voice or hats. Extend `tools/mixlearn` to fit plausible EQ ranges only where original sources are available and aligned to the recorded mix, and hold out complete recordings for evaluation. Treat these fits as estimates since level changes and mastering can look like EQ.

### 6. Grow the deck controls around those foundations

- Keep MyDJ's automated set flow. First ship useful edits for the upcoming transition, such as selecting a cue or phrase, adjusting the grid anchor, setting a blend length, and replanning the unplayed part of the set. Persist cue points and loops in track time so they survive a tempo change and deck export/import.
- Add independent transport, quantized hot cues and loops, deck sync, key lock and live mixer controls once the player can apply them per deck. Tempo sync, beat phase and phrase alignment should each have a visible state. Present a short manual handover path alongside Automix and exercise both on the same pair.

### Verification and source material

- Compare the live planner against a frozen baseline on identical inputs. Use seed 33 for tuning and reserve seed 11 for the final held-out comparison. Record pair and playlist counts, harmonic clashes during sustained overlaps, beat residual, vocal overlap, early cuts, move distribution and abrupt low-end changes. Use `tools/eval_engine.py` for policy metrics and rendered windows or the judge for signal metrics. Review A/B renders by ear with the output turned down.
- Run the Svelte check, production build, Python import and focused tests, and `cargo check --locked` for native changes. Verify beat alignment and waveform contrast with deterministic no-audio captures before tuning the model.
- VirtualDJ documents shared rhythm and measure markers, variable BPM anchors, cue and mix points, and editable Automix behavior. Those are workflow references for the MyDJ deck. [Rhythm Wave](https://virtualdj.com/manuals/virtualdj/interface/topsection/rhythmwave.html), [BPM Editor](https://virtualdj.com/manuals/virtualdj/editors/bpmeditor.html), [POI Editor](https://virtualdj.com/manuals/virtualdj/editors/poieditor.html), [Automix](https://virtualdj.com/manuals/virtualdj/interface/browser/sideview/automix.html).
- The CDJ-3000 documents stacked three-band waveforms. The CDJ-3000X documents a phase meter and grid adjustment. The DJM-A9 gives each channel direct access to three EQ/ISO knobs. Use those as references for readout hierarchy and quick controls. The frequency and Q editor is a MyDJ extension. [CDJ-3000](https://www.pioneerdj.com/en/product/dj-players-turntables/cdj-3000/), [CDJ-3000X manual](https://downloads.support.alphatheta.com/manuals/dj-players/CDJ-3000X/CDJ-3000X_DRI1956B_manual.pdf#page=24), [DJM-A9](https://www.pioneerdj.com/en/product/dj-mixers/djm-a9/).
