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

## Permissions

| Permission | Lets the addon |
|---|---|
| `now-playing` | See what is playing and what is up next |
| `request` | Search the library, list it, and put requests in the set |
| `deck` | Skip, go back, pause, resume and set the volume |
| `announce` | Speak over the mix |
| `set` | Build a new set from the library and start it |

Unknown permissions in a manifest are ignored.

## Connecting

The API is at `http://127.0.0.1:47800`. Every call sends the key:

    Authorization: Bearer <key>

For an addon on another device, open Addons, Connection: add this PC's address on a private
network (a VPN such as ZeroTier or Tailscale, never a public address) and the other device's
address. Other devices are refused unless they are on that list, and they still need the key.

MyDJ refuses any request that comes from a web page (one with an `Origin` header). After five
wrong keys in a minute (calls with no key at all do not count), the address is locked out for a minute. Bodies are JSON objects of at
most 64 KB. Calls and their results, without their arguments, are listed under Addons, Recent
calls, and in `activity.log` in the addons folder.

## Calls

| Call | Permission | Body | Answer |
|---|---|---|---|
| `GET /v1/hello` | any | | `app`, `version`, `addon`, `permissions` |
| `GET /v1/status` | `now-playing` | | `set`, `playing`, `mood`, `volume`, `now` (title, bpm, key, elapsed, left), `upNext`, `preparing`, `progress`, `readyToPlay` |
| `POST /v1/search` | `request` | `query`, `limit` | `results`: id and title, best match first |
| `POST /v1/library` | `request` | `query`, `offset`, `limit` (up to 200) | `total`, `songs`: id, title, bpm, key, genre, minutes |
| `POST /v1/request` | `request` | `query` | `title`, `when`, `others` |
| `POST /v1/prepare` | `set` | `songs` (ids or titles), `mood` (chill, normal, hype, auto), `aiOrder`, `play`, `replace` | `accepted`, `unresolved`; then follow `status` |
| `POST /v1/skip`, `/v1/back` | `deck` | | `from`, `to` |
| `POST /v1/pause`, `/v1/resume` | `deck` | | `playing` |
| `POST /v1/volume` | `deck` | `volume` from 0 to 1 | `volume` |
| `POST /v1/announce` | `announce` | `text`, up to 400 characters | `seconds`, `voice`, `note` |

Errors come back as `{"error": "..."}` with a sentence a person can read (never a file path): 400 when MyDJ cannot do
it (no set loaded, no such song), 401 for a wrong key, 403 for a missing permission, 503 when the
app did not answer in time.

Song names are matched by words, accents ignored: `"dagilmak istiyorum"` finds
"Dağılmak İstiyorum". For "title by artist", MyDJ tries the title alone if the whole phrase finds
nothing.

`prepare` answers at once. Songs MyDJ has not heard before take about half a minute each; follow
`status`. It refuses to replace a set that is already loaded unless `replace` is true, because
the music stops.

## Announcements

MyDJ cleans the text first: links, emoji and markup are never read out. With the Microsoft online
voice (the default), text in Cyrillic is spoken with the Bulgarian voice and anything else with
the English voice; both are chosen in Settings, Announcements. The music ducks under the voice
and comes back after it. Offline, English falls back to the Windows voice; Bulgarian fails with
an error, since the Windows voice cannot read it.
