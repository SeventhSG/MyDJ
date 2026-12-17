<p align="center">
  <img src="branding/png/mydj-appicon.png" width="112" alt="MyDJ logo">
</p>

<h1 align="center">MyDJ</h1>

<p align="center"><b>An AI DJ for Windows that mixes your own music like a person would.</b></p>

<p align="center">
  <a href="https://github.com/SeventhSG/MyDJ/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/SeventhSG/MyDJ?color=ff6a2b&label=release"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-1b1c1f">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-1b1c1f"></a>
</p>

<p align="center">
  <img src="docs/images/live.gif" width="900" alt="MyDJ at the decks: two platters, the mixer, both waveforms, the next move and why, with the AI's hands on the controls">
</p>

Pick songs from your own library, tell MyDJ what the room is like, and it plays a continuous set.
It listens to every song first (beats, key, where the vocals sit, where each verse and chorus
starts) and plans every handover the way a DJ would: on the phrase, on the hook, and never over
a singer mid-word.

## What it does

- **Reads the room.** Chill plays songs out with long, smooth blends. Normal leaves after the
  second chorus. Hype plays one verse and the hook, then jumps. Auto builds and rests across the
  set. A song never leaves before its biggest hook has played.
- **Thinks in song parts.** It knows the intro, verses, choruses, drops and outro of every song,
  leaves on a phrase line and lands on one: a chorus straight into the next chorus, a verse into
  a verse.
- **Real DJ moves, not crossfades.** Lyric loops scratched into the next drop, roll into drop,
  bends, mashups, a vocal over the next beat, drums first intros, acapella drops, bass swaps,
  filter swaps and builds, a back and forth trade, and a beat juggle that swaps only the beats
  while the first singer rides on. The showy ones only go to pairs that truly sync. Soft songs
  only get the gentle moves: an ease, a filter out, a long blend.
- **Lands on a line, not in the middle of one.** The next song comes in where its singer or
  rapper starts a line, never halfway through a bar of words.
- **Matches tempo and key.** It grades every pair (tempo within a few percent, keys the same,
  relative or next door on the Camelot wheel) and only lets the showy moves loose on pairs that
  fit. Genres are recognised by ear (melodic rap included) and the order keeps each genre
  together instead of jumping between worlds. A focus picker steers the rest of the set to a
  vibe or a genre.
- **Vocal aware.** It separates the voice from the beat, so the next song's vocals come in on a
  line, never on top of the last one.
- **Learns.** Thumbs up or down on any transition. Behind that sits a model trained on thousands
  of judged transitions that picks the move each pair of songs suits best.
- **Starts in seconds.** A big playlist starts after the first few transitions are planned; the
  whole queue shows right away and the rest is planned in order while the set plays.
- **Your own sounds, in key.** Drop a pack of keyed risers and booms (one file per root note,
  the note at the end of the name, like `Riser C.wav` or `Boom F#_Gb.wav`) into
  `%LOCALAPPDATA%\MyDJ\sounds\fx` and MyDJ plays the one in the song's key, with the riser
  peaking on the drop. A soundboard and a pad of live FX sit next to the decks.
- **Live controls.** Requests slot in after the next song. An FX pad has filter, echo, rolls,
  scratches, builds and a speed control that slows the whole mix down.
- **Take a set anywhere.** Export the deck or any playlist as one `.mydjdeck` file: the songs
  and everything MyDJ learned about them. Import it on a laptop and it is ready to play, with no
  waiting for it to listen again.
- **Updates itself.** A new version downloads in the background and installs when nothing is
  playing.
- **Light on older PCs.** The engine idles at about 150 MB and only loads its AI models while it
  learns a song. If a PC cannot keep the deck smooth, the visuals switch to a lighter mode by
  themselves; the music plays from its own audio thread either way.
- **Addons.** A helper such as a voice assistant can run the deck: build a set, take requests,
  skip, pause and speak announcements over the mix. Off until you turn one on, each with its own
  key and only the permissions it asked for. See [docs/ADDONS.md](docs/ADDONS.md).
- **Your files stay yours.** It plays local files from your own folders and never uploads them.
  Announcements with the online voice send their text to Microsoft's speech service.

## A look inside

<p align="center">
  <img src="docs/images/deck.png" width="900" alt="The decks mid set: the set strip, both waveforms, platters with the AI's hands, the mixer, the next move with a rating, live FX, pads, sounds and the queue">
</p>

<table>
  <tr>
    <td width="50%"><img src="docs/images/library.png" alt="The library: playlists as folders, each with a genre, and Export"></td>
    <td width="50%"><img src="docs/images/mood.png" alt="Prepping a set: what is the room like right now?"></td>
  </tr>
  <tr>
    <td align="center"><sub>A library like a DJ browser: playlists as folders, genre, BPM and key for every song.</sub></td>
    <td align="center"><sub>Tell it the room, and it plans the order and every transition before the first beat.</sub></td>
  </tr>
</table>

## How a set is made

```mermaid
flowchart LR
    A[Your songs] --> B[Listen<br/>beats, key, stems,<br/>verses and hooks]
    B --> C[Plan<br/>order by energy and fit,<br/>exit and landing points]
    C --> D[Pick the move<br/>rules + a trained model<br/>+ your thumbs]
    D --> E[Render<br/>stems, EQ, loops,<br/>scratches, FX]
    E --> F((Decks))
    F -- thumbs up/down --> D
```

Every transition comes with a plain reason on screen, for example: *"A leaves on its section line
at bar 51. A's last line loops two times over B's beat, then gets scratched. B's rapper comes in
right after."*

## Install

1. Download `MyDJ_0.3.1_x64-setup.exe` from the [latest release](https://github.com/SeventhSG/MyDJ/releases/latest).
2. Run it. Windows SmartScreen may warn about an unknown publisher, because the installer is not
   code-signed yet: choose **More info**, then **Run anyway**.
3. **First launch sets up the AI engine once.** MyDJ downloads its own private copy of Python
   and its AI libraries into `%LOCALAPPDATA%\MyDJ` (a large download, mostly PyTorch; plan for a
   few GB of disk space). Keep the app open until it says the engine is ready. Later launches
   start straight away.

From 0.3.0 on, MyDJ updates itself. Coming from 0.1.0 or 0.2.0, install the latest by hand once.
An update is only installed when it matches the checksum published with its GitHub release.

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
`app\src-tauri\target\release\bundle\nsis\`. Publish it with a `.sha256` file next to it
(`MyDJ_<version>_x64-setup.exe.sha256`), or installed copies will not update themselves to it.

## How it is built

| Part | Where | What |
|---|---|---|
| Engine | `src/mydj` | Python. Beat tracking ([Beat This!](https://github.com/CPJKU/beat_this)), stem separation ([Demucs](https://github.com/facebookresearch/demucs)), song structure, the transition planner, the move model and the renderer. |
| App | `app` | [Tauri](https://tauri.app) 2 with Svelte 5. The audio player and FX run in Rust. |
| Tools | `tools` | The judge, training and listening tools the engine is tuned with. |
| Logo | `branding` | The mark and its rules. |

`BUILD-NOTES.md` is the running log of how the mixing engine got where it is.

## Credits

Made by [SeventhSG](https://github.com/SeventhSG).

## License

[MIT](LICENSE). The libraries MyDJ downloads on first launch keep their own licenses.
