<p align="center">
  <img src="branding/png/mydj-appicon.png" width="112" alt="MyDJ logo">
</p>

<h1 align="center">MyDJ</h1>

<p align="center">An AI DJ for Windows that mixes your own music like a person would.</p>

---

Pick songs from your own library, tell MyDJ what the room is like, and it plays a continuous set.
It listens to every song first (beats, key, where the vocals sit, where each verse ends) and plans
every handover so that no singer gets cut off mid-word.

## What it does

- **Reads the room.** Four moods: Chill (long, smooth blends), Normal, Hype (fast cuts to the
  hooks) and Auto, which builds and rests across the set.
- **Real DJ moves, not crossfades.** Lyric loops that scratch into the next drop, roll into drop,
  rewinds, drums-first intros, back and forth vocal trades, bends, filter swaps and blends. Soft
  songs only get the gentle moves.
- **Vocal aware.** It separates the voice from the beat, so the next song's vocals come in on a
  line, never on top of the last one.
- **Learns from you.** Thumbs up or down on any transition; the planner takes the votes into
  account from then on.
- **Live controls.** Requests slot in after the next song. An FX pad has filter, echo, roll,
  scratch and a speed control that slows the whole mix down with reverb.
- **Addons.** A helper such as a voice assistant can run the deck: build a set, take requests,
  skip, pause and speak announcements over the mix in English or Bulgarian. Off until you turn
  one on, each with its own key and only the permissions it asked for. See
  [docs/ADDONS.md](docs/ADDONS.md).
- **Your files stay yours.** It plays local files from your own folders and never uploads them.
  Announcements with the online voice send their text to Microsoft's speech service.

## Install

1. Download `MyDJ_0.2.0_x64-setup.exe` from the [latest release](https://github.com/SeventhSG/MyDJ/releases/latest).
2. Run it. Windows SmartScreen may warn about an unknown publisher, because the installer is not
   code-signed yet: choose **More info**, then **Run anyway**.
3. **First launch sets up the AI engine once.** MyDJ downloads its own private copy of Python
   and its AI libraries into `%LOCALAPPDATA%\MyDJ` (a large download, mostly PyTorch; plan for a few GB of disk space). Keep the app open until
   it says the engine is ready. Later launches start straight away.

Needs Windows 10 or 11 (64-bit) and an internet connection for the first launch. Mixing runs on
the CPU; a new song takes about half a minute to analyse, songs it has heard before are instant.

To uninstall, use Windows Settings, Apps. The engine and your analysis cache stay in
`%LOCALAPPDATA%\MyDJ`; delete that folder to remove them too.

## Build from source

You need [Node.js](https://nodejs.org), [Rust](https://rustup.rs) and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync                      # the Python engine and its packages, in .venv
cd app
npm ci
npx tauri dev                # runs the app against the engine in this checkout
```

To build the installer: `powershell -File tools\build-release.ps1`. It lands in
`app\src-tauri\target\release\bundle\nsis\`.

## How it is built

| Part | Where | What |
|---|---|---|
| Engine | `src/mydj` | Python. Beat tracking ([Beat This!](https://github.com/CPJKU/beat_this)), stem separation ([Demucs](https://github.com/facebookresearch/demucs)), the transition planner and the renderer. |
| App | `app` | [Tauri](https://tauri.app) 2 with Svelte 5. The audio player and FX run in Rust. |
| Logo | `branding` | The mark and its rules. |

`BUILD-NOTES.md` is the running log of how the mixing engine got where it is.

## Credits

Made by [SeventhSG](https://github.com/SeventhSG).

## License

[MIT](LICENSE). The libraries MyDJ downloads on first launch keep their own licenses.
