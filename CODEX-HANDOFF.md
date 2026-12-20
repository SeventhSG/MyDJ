# Message for Codex: continue the MyDJ pro deck work

Read `DECK-PRO-PLAN.md` first, the "Handoff state" section at the bottom says exactly what is
already changed (uncommitted) and what is not.

Rules for this repo (from `Documents/Projects/CLAUDE.md`):
- No em dashes or en dashes anywhere. No AI signature in commits or code; author is SeventhSG.
- Never start audio playback yourself; hand listening to Ozan and tell him to turn output down.
- Never run plain `uv sync` (CUDA torch and faster-whisper are hand installed). Use `.venv/Scripts/python.exe`.
- MyDJ is public: never mention DEX, the Pi or 10.144 addresses.
- Edits: assert unique anchors before replacing text (a sliced edit once wiped 760 lines).
- Tuning benchmark is seed 33; seed 11 is held out, never tune on it.
- Measure instead of asserting; say plainly what was not done.

Next steps, in order:
0. Read "Fine waveform" at the end of DECK-PRO-PLAN.md: that is where Ozan stopped, tuning the
   deck wave to match his reference picture. Keep screenshotting while you tune (the app runs in
   dev mode via tools/launch-mydj.cmd, Svelte edits reload live, serve.py hot-swaps).
1. Screenshot the deck (wave contrast, real-section phrase lines and bass heat are in) (`app`, Tauri + Svelte) and check the new phrase lines and red bass colouring
   in `app/src/lib/ui/Wave.svelte`. Snap phrase lines to real section starts if the engine sends
   them (look at what `serve.py` puts in the deck payload).
2. Score the key changes with `tools/eval_engine.py <music folders> --seed 33` before and after
   (ask Ozan for the folders). Keep or tune the weights in `planner.py pair_cost` and `livemix.py`.
3. Coloured band waveform: store low/mid/high band energy per bar in the analysis, draw it, and
   feed a power curve to the planner (plan item 2).
4. Then plan items 1, 3, 4, 5, 6, 7 in `DECK-PRO-PLAN.md`.

Run svelte-check (`cd app; npx svelte-check --threshold error`) and a Python import check after each change.
