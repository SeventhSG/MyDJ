# Addons

An addon is a program outside MyDJ, such as a voice assistant or a party bot, that runs the deck
through a small HTTP API on your PC. Nothing listens until you turn an addon on.

## Install one

1. Make a folder `%LOCALAPPDATA%\MyDJ\addons\<id>` and put a `manifest.json` in it:

   ```json
   {
     "id": "party-bot",
     "name": "Party Bot",
     "version": "1.0.0",
     "description": "Takes requests from the guests.",
     "permissions": ["now-playing", "request"]
   }
   ```

   The folder name must equal `id`: lower case letters, digits and `-`, at most 32 characters.
2. Open MyDJ, Addons. The addon shows up there. Turn it on.
3. Show or copy its key and give it to the addon. Anyone with the key can do what the addon
   may do, so keep it out of chats. New key makes a fresh one and the old one stops working.

## An addon that lives inside MyDJ

A manifest can also name two files in the addon's own folder:

```json
{ "program": "party-bot-1.0.0.exe", "page": "page.html" }
```

**The program** runs, without a window, while the addon is on. MyDJ starts it, starts it again if it
stops, and ends it when the addon is turned off or MyDJ closes. It has the rights of the Windows
account, like any program, so the Addons page says so before you turn it on. An addon that gains
a program in an update is off until you turn it on again. To update, install the new version
under a new file name and point the manifest at it: MyDJ switches the next time Addons is opened.

**The page** is one HTML file, with its script and style inside, shown under Addons. It runs in a
sandboxed frame: no network, no files, no windows, no forms, and no access to MyDJ or to other
addons. It can only send messages to its own program:

```js
parent.postMessage({ cmd: "hello" }, "*");              // to the program
addEventListener("message", (e) => {
  if (e.source !== parent) return;
  e.data.program;   // from the program
  e.data.mydj;      // from MyDJ: { running, dark, theme: { bg, panel, text, accent, ... } }
});
```

The program and MyDJ exchange lines of JSON over the program's input and output, up to 1 MB each:

| Direction | Line |
|---|---|
| to the program | `{"mydj": {"api": "http://127.0.0.1:47800", "key": "...", "version": "..."}}`, first and after New key |
| to the program | `{"page": ...}`: what the page sent |
| from the program | `{"page": ...}`: passed to the page |
| from the program | `{"badge": 3}`: the number on the Addons tab, 0 for none |

The key comes this way, so nobody has to copy it. It never goes to the page. When its input ends,
the program has 3 seconds to stop before MyDJ ends it.

## Permissions

| Permission | Lets the addon |
|---|---|
| `now-playing` | See what is playing and what is up next |
| `request` | Search the library, list it, and put requests in the set |
| `deck` | Skip, go back, pause, resume and set the volume |
| `announce` | Speak over the mix |
| `set` | Build a new set from the library and start it |
| `download` | Look songs up on YouTube and download the ones it picks into the library |

Unknown permissions in a manifest are ignored.

## Connecting

The API is at `http://127.0.0.1:47800`. Every call sends the key:

    Authorization: Bearer <key>

For an addon on another device, open Addons, Connection: add this PC's address on a private
network (a VPN such as ZeroTier or Tailscale, never a public address) and the other device's
address. Other devices are refused unless they are on that list, and they still need the key.

MyDJ refuses any request that comes from a web page (one with an `Origin` header). After five
wrong keys in a minute (calls with no key at all do not count), the address is locked out for a minute. Bodies are JSON objects of at
most 64 KB. Calls and their results, without their arguments and without plain `status` looks, are listed under Addons, Recent
calls, and in `activity.log` in the addons folder.

## Calls

| Call | Permission | Body | Answer |
|---|---|---|---|
| `GET /v1/hello` | any | | `app`, `version`, `addon`, `permissions` |
| `GET /v1/status` | `now-playing` | | `set`, `playing`, `mood`, `volume`, `now` (id, title, bpm, key, elapsed, left), `upNext` (the next 5 titles), `queue` (id and title of every song to come, up to 300), `preparing`, `progress`, `readyToPlay` |
| `POST /v1/search` | `request` | `query`, `limit` | `results`: id and title, best match first |
| `POST /v1/library` | `request` | `query`, `offset`, `limit` (up to 200) | `total`, `songs`: id, title, bpm, key, genre, minutes |
| `POST /v1/request` | `request` | `query`, or `id` for one exact song | `id`, `title`, `when`, `after`, `others` |
| `POST /v1/prepare` | `set` | `songs` (ids or titles), `mood` (chill, normal, hype, auto), `aiOrder`, `play`, `replace` | `accepted`, `unresolved`; then follow `status` |
| `POST /v1/skip`, `/v1/back` | `deck` | | `from`, `to` |
| `POST /v1/pause`, `/v1/resume` | `deck` | | `playing` |
| `POST /v1/volume` | `deck` | `volume` from 0 to 1 | `volume` |
| `POST /v1/announce` | `announce` | `text`, up to 400 characters | `seconds`, `voice`, `note` |
| `POST /v1/find-online` | `download` | `query`, or `id` of one video; `limit` up to 8 | `results`, best first: id, title, channel, duration, `library` (id and title when that song is already there) |
| `POST /v1/download` | `download` | `id` of one video | `job`, `status`; then follow `downloads` |
| `GET /v1/downloads` | `download` | | `downloads`, this addon's own: job, video, status, percent, title, `song` (its library id once ready), error |
| `POST /v1/download-stop` | `download` | `job` | the same as in `downloads` |

Errors come back as `{"error": "..."}` with a sentence a person can read (never a file path): 400 when MyDJ cannot do
it (no set loaded, no such song), 401 for a wrong key, 403 for a missing permission, 503 when the
app did not answer in time.

Song names are matched by words, accents ignored: `"dagilmak istiyorum"` finds
"Dağılmak İstiyorum". For "title by artist", MyDJ tries the title alone if the whole phrase finds
nothing.

`prepare` answers at once. Songs MyDJ has not heard before take about half a minute each; follow
`status`. It refuses to replace a set that is already loaded unless `replace` is true, because
the music stops.

## Downloads

`download` takes the 11-character id of one YouTube video and nothing else: no link, no search words.
MyDJ looks the video up itself and refuses live streams, videos longer than 10 minutes and files over
40 MB. An addon can have five songs on their way at a time. The status goes from `getting` to
`preparing` (MyDJ learns the song) to `ready`, or to `failed` with a sentence in `error`. The song
lands in the same folder as with Get songs, under the same personal use setting. A `ready` song is in
the library: put it in the set with `request` and its `song` id. The list is empty after a restart.

If you turned on the YouTube sign-in in Settings and YouTube asks for it, these calls use it too. Leave it
off when guests can ask for songs.

`find-online` puts the official audio or video of the song first and leaves out live takes, covers,
sped up copies and mixes unless the words ask for them.

## Announcements

MyDJ cleans the text first: links, emoji and markup are never read out. With the Microsoft online
voice (the default), text in Cyrillic is spoken with the Bulgarian voice and anything else with
the English voice; both are chosen in Settings, Announcements. The music ducks under the voice
and comes back after it. Offline, English falls back to the Windows voice; Bulgarian fails with
an error, since the Windows voice cannot read it.
