<p align="center">
  <img src="branding/png/mydj-appicon.png" width="112" alt="MyDJ logo">
</p>

<h1 align="center">MyDJ</h1>

<p align="center"><b>An AI DJ that mixes your own music like a person would.</b><br>
On your PC, on your Mac, and in your pocket.</p>

<p align="center">
  <a href="https://github.com/SeventhSG/MyDJ/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/SeventhSG/MyDJ?color=ff6a2b&label=release"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-1b1c1f">
  <img alt="macOS 14 or later, Apple Silicon" src="https://img.shields.io/badge/macOS-Apple%20Silicon-1b1c1f">
  <img alt="Android 8 or later" src="https://img.shields.io/badge/Android-8%2B-1b1c1f">
  <a href="LICENSE"><img alt="GPL-3.0 license" src="https://img.shields.io/badge/license-GPL--3.0-1b1c1f"></a>
</p>

<p align="center">
  <a href="https://github.com/SeventhSG/MyDJ/releases/latest"><b>Download</b></a> &nbsp;|&nbsp;
  <a href="#install">Install</a> &nbsp;|&nbsp;
  <a href="#mydj-on-your-phone">Phone app</a> &nbsp;|&nbsp;
  <a href="#how-a-set-is-made">How it works</a>
</p>

<p align="center">
  <img src="docs/images/live.gif" width="900" alt="MyDJ at the decks: two platters, the mixer, both waveforms, the next move and why, with the AI's hands on the controls">
</p>

Pick songs from your own library, tell MyDJ what the room is like, and it plays a continuous set.
It listens to every song first (beats, key, where the vocals sit, where each verse and chorus
starts) and plans every handover the way a DJ would: on the phrase, on the hook, and never over
a singer mid-word.

## Share the switch

<table>
  <tr>
    <td width="38%"><img src="docs/images/clip.gif" alt="A vertical transition video: NEXT! by NCTS turns into Love by INNA, the equalizer bars become a spinning record at the switch"></td>
    <td>
      <h3>Transition videos</h3>
      <p>A transition too good to keep to yourself? Press the film button on the deck and MyDJ
      turns it into a 30 second video: both song names, lights that follow the music, and an
      equalizer that changes the moment the song does.</p>
      <ul>
        <li>Vertical for stories, or horizontal</li>
        <li>Bars, ring, wave or dots, or leave it on automatic</li>
        <li>1080p with sound, saved in your Videos folder or wherever you choose</li>
      </ul>
    </td>
  </tr>
</table>

## The DJ

- **Reads the room.** Chill plays songs out with long, smooth blends. Normal leaves after the
  second chorus. Hype plays one verse and the hook, then jumps. Auto builds and rests across the
  set, or draw the energy of the night yourself. **Full vibe mix** plays only the best part of
  every song, 15 to 35 seconds each.
- **Real DJ moves, not crossfades.** Lyric loops scratched into the next drop, rolls, mashups, a
  vocal over the next beat, drums first intros, acapella drops, bass swaps, builds, a back and
  forth trade, and a beat juggle. The showy ones only go to pairs that truly sync. Two songs that do
  not can get a Filter Echo: three echoes, a moment of silence, then the next song hits. Soft songs only
  get the gentle moves.
- **Tuned by ear.** The song order and the moves were picked in blind listening tests: loops that
  run on, drums that do not line up and landings on nothing special now cost a transition its place.
  A small model fitted on 230 listening votes has a say in every move.
- **Vocal aware.** It separates the voice from the beat, so the next singer comes in at the start
  of a line and never on top of the last one.
- **Matches tempo, key and genre.** Every pair is graded on tempo and on the Camelot wheel. Genres
  are recognised by ear, and the order keeps each one together instead of jumping between worlds.
- **Thinks in song parts.** It knows the intro, verses, choruses, drops and outro of every song,
  leaves on a phrase line and lands on one.
- **Learns from you.** Thumbs up or down on any transition, or a note in your own words. Every
  move comes with a plain reason on screen.

## Remix (beta)

Two songs become one new track: the voice of one over the beat of the other.

- **Pick two songs,** or pick many and MyDJ ranks the pairs that fit best, each with the reasons.
- **Built like a track.** Intro, verse, build, hook, the other song's hook, break and outro. Both songs
  are laid beat by beat on one steady tempo, and the voice moves up or down by at most three semitones when
  the keys would clash.
- **Listen, try another version, swap voice and beat,** then save it as MP3, M4A, FLAC or WAV.

It is a beta: some pairs will not work, and it is on the computer only for now.

## The booth

<p align="center">
  <img src="docs/images/deck.webp" width="900" alt="The decks mid set: the set strip, both waveforms, platters with the AI's hands, the mixer, the current move with a rating, live FX, pads, sounds and the queue">
</p>

<table>
  <tr>
    <td width="50%"><img src="docs/images/get-songs.webp" alt="Get songs: a playlist opened from a link, with a tick box for every song, the folder and the playlist to add them to"></td>
    <td width="50%"><img src="docs/images/visuals.webp" alt="The visuals: a ring of light that follows the music, full window"></td>
  </tr>
  <tr>
    <td valign="top"><b>Get songs.</b> Paste a YouTube or YouTube Music playlist, tick the songs you want, choose the folder. Songs you already have are left out.</td>
    <td valign="top"><b>Visuals.</b> Scenes that move with the beat, with confetti on the big drops, full screen or in a second window for the TV.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/equalizer.webp" alt="The equalizer in Settings: six bands and presets"></td>
    <td width="50%"><img src="docs/images/holiday.webp" alt="The holiday theme: string lights, red gloves and a New Year countdown"></td>
  </tr>
  <tr>
    <td valign="top"><b>Equalizer.</b> Six bands and presets for your speakers. The mix itself stays as it is.</td>
    <td valign="top"><b>Ten themes and a holiday one,</b> with lights, snow and a New Year countdown.</td>
  </tr>
</table>

- **Live controls.** Requests slot in after the next song. Filter, echo, rolls, scratches, builds,
  a soundboard and a speed control that slows the whole mix down.
- **Midnight show.** On 31 December, while a set plays, the last minute counts down and 00:00 brings
  the sub drop, a cheer and fireworks. One button stops it.
- **Announcements.** Type it and MyDJ says it over the music, now or at a set time.
- **Your own sounds, in key.** Drop a pack of keyed risers and booms (one file per root note,
  the note at the end of the name, like `Riser C.wav` or `Boom F#_Gb.wav`) into
  `%LOCALAPPDATA%\MyDJ\sounds\fx` and MyDJ plays the one in the song's key, with the riser
  peaking on the drop.
- **Starts in seconds.** A big playlist starts after the first few transitions are planned; the
  rest is planned in order while the set plays.
- **Take a set anywhere.** Export the deck or any playlist as one `.mydjdeck` file: the songs
  and everything MyDJ learned about them.
- **Light on older PCs.** The engine idles at about 150 MB and only loads its AI models while it
  learns a song.
- **Addons.** A helper such as a voice assistant can run the deck. Off until you turn one on, each
  with its own key and only the permissions it asked for. An addon can bring its own page inside MyDJ. See [docs/ADDONS.md](docs/ADDONS.md).

## MyDJ on your phone

<p align="center">
  <img src="docs/images/phone.webp" width="900" alt="The Android app: playing, the library, a mix saved on the phone, and the phone's own equalizer">
</p>

Your computer does the mixing, your phone gets the music. Pair them once with a code, at home or
away from it. The connection between the two is encrypted.

- **Listen.** The whole set plays on your phone, with lock screen and headset controls.
- **Remote.** The music stays on the computer's speakers and the phone runs the deck.
- **Saved mixes.** Copy a finished set to the phone and play it with no computer and no internet,
  transitions included. It copies in the background, with the progress in a notification.
- **Its own sound.** An equalizer, mono sound for one earbud, and a sleep timer.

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

Get the file for your device from the [latest release](https://github.com/SeventhSG/MyDJ/releases/latest).

| | File | Needs |
|---|---|---|
| **Windows** | `MyDJ_<version>_x64-setup.exe` | Windows 10 or 11, 64-bit |
| **macOS** | `MyDJ_<version>_aarch64.dmg` | Apple Silicon (M1 or later), macOS 14 or later |
| **Android** | `MyDJ-Phone-<version>.apk` | Android 8 or later, and MyDJ on a computer |

**Windows.** Run the installer. SmartScreen may warn about an unknown publisher, because the
installer is not code-signed yet: choose **More info**, then **Run anyway**. MyDJ sets up its
AI engine when you first open it, which takes a few minutes and needs internet: about 1 GB, plus
about 0.6 GB on PCs with an NVIDIA card. The AI models run on NVIDIA, AMD and Intel graphics
cards, integrated ones too, and on the processor if there is none that can.

**macOS.** This is the first Mac version, so expect rough edges and please
[report them](https://github.com/SeventhSG/MyDJ/issues). Open the disk image and drag MyDJ to
Applications. The app is not signed by Apple yet, so the first start is blocked: open **System
Settings, Privacy & Security** and choose **Open Anyway**. MyDJ then sets up its AI engine; keep
it open until it says the engine is ready.

**Android.** Open the APK on the phone and allow the install when Android asks. In MyDJ on the
computer, turn on **Settings, Phone** and type the code it shows into the app.

On Windows, MyDJ updates itself: a new version downloads in the background and installs when
nothing is playing, and only when it matches the checksum published with its release.

Mixing runs on the CPU. A new song takes about half a minute to analyse, songs it has heard before
are instant.

To uninstall on Windows, use Settings, Apps. The engine and your analysis cache stay in
`%LOCALAPPDATA%\MyDJ`; delete that folder to remove them too.

## Your files stay yours

MyDJ plays local files from your own folders and never uploads them. The phone link carries the
music only between your own devices. Announcements with the online voice send their text to
Microsoft's speech service. Downloading is for personal, non-commercial use: YouTube's terms and
the artists' rights still apply, and social apps may mute a video with music you have no rights to.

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

The Mac app is built on GitHub (`.github/workflows/macos.yml`), and the Android app with
`android/build.sh` (JDK 17 and the Android SDK, no Gradle).

## How it is built

| Part | Where | What |
|---|---|---|
| Engine | `src/mydj` | Python. Beat tracking ([Beat This!](https://github.com/CPJKU/beat_this)), stem separation ([Demucs](https://github.com/facebookresearch/demucs)), song structure, the transition planner, the move model and the renderer. The models run on [ONNX Runtime](https://onnxruntime.ai); their weights are downloaded from their authors on your computer, not shipped with MyDJ. |
| App | `app` | [Tauri](https://tauri.app) 2 with Svelte 5. The audio player and FX run in Rust. |
| Phone | `android`, `relay` | The Android app around the same interface, and the small server that helps phone and computer find each other. |
| Tools | `tools` | The judge, training and listening tools the engine is tuned with. |
| Logo | `branding` | The mark and its rules. |

`BUILD-NOTES.md` is the running log of how the mixing engine got where it is.

## Credits

Made by [SeventhSG](https://github.com/SeventhSG).

## License

Copyright (C) 2026 SeventhSG. [GPL-3.0-or-later](LICENSE). Versions up to 0.9.0 were released under the MIT license. The libraries MyDJ downloads on first launch keep their own licenses.
