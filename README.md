# Discord music bot: backend overhaul

Commands are unchanged, plus one new one (`/album`). Everything behind them was rebuilt.

## Files

| File | Job |
|---|---|
| `bot.py` | Discord commands and embeds only. Thin. |
| `player.py` | Per-server state machine: queue, autoplay queue, what plays next. |
| `metadata.py` | Song / album / video recognition (Deezer, iTunes fallback, MusicBrainz for mixtapes). Replaces `musicbrainz.py`. |
| | YouTube Music (in `recommend.py`) is also a song source, after Deezer and iTunes. |
| `matching.py` | The text-matching rules. Pure functions, no network. |
| `youtube.py` | yt-dlp calls and the "which upload do we play" scoring. |
| `recommend.py` | YouTube Music (autoplay radio, and song recognition), Deezer artist radio as backup. Replaced `lastfm.py`. |
| `models.py` | `Song`, `TrackMeta`, etc. |
| `diagnose.py` | Command-line tool: shows what the bot would do for an input. |
| `config.py` | Every setting, its default and its check. |
| `audiowatch.py` | Logs a line whenever audio played sped up, and why (see *Sped-up audio* below). |
| `start.sh` | Container entry point: upgrades yt-dlp and ytmusicapi, then starts the bot. |
| `unraid/` | The Unraid template and `SETUP.md`, the install guide to give people. |
| `.github/workflows/build.yml` | Builds, tests and publishes the image on every push to `main`. |
| `tests/` | 275 offline tests. `tests/live/` holds 52 checks against the real services. |

Delete `musicbrainz.py` (the old client). The `MUSICBRAINZ_*` variables in `.env` are still used: they identify the bot to MusicBrainz, which is now the mixtape fallback for `/album`.

## What changed, by request

### 1. Song recognition

**Problem.** MusicBrainz has to be told which words are the artist and which are the title. The old code guessed the artist from the whole string, then fuzzy-compared the whole string against `artist - track`, so word order, a missing artist, or extra words all hurt.

**Fix.** Recognition now uses Deezer's search (no API key), with iTunes as a fallback if Deezer is down or finds nothing. Both take one free-text box and return popularity-ranked tracks *with durations*. No separator rule: `creep radiohead`, `Radiohead - Creep`, `creep by radiohead lyrics` are the same query.

The match is scored on three numbers instead of one string ratio (`matching.py`):

- how much of the candidate's **title** is in what you typed
- how much of its **artist** is in what you typed
- how much of **what you typed** is explained by the candidate

On top of that:

- Typos are tolerated per word (`kendrik` = `kendrick`); short words must match exactly.
- Stylised names are normalised (`A$AP` = `asap`, `AC/DC` = `acdc`, `m.A.A.d` = `maad`, accents stripped).
- Words like `lyrics`, `official audio`, `hd` are ignored.
- Live / remix / karaoke / acoustic / clean versions lose unless you asked for them. "Live Forever" is not treated as a live version.
- A title with no artist (`mr brightside`) is not settled from the catalog, because every recording of that title ties and the catalog lists covers first. It is searched on YouTube as typed, whose top result is the famous version, and identified from that video. Typing the artist is the reliable path.
- If the search finds nothing, it retries with each word left out in turn, which rescues single typos and stray words.

**Safety net.** If the text still is not identified, the bot searches YouTube with your words as before, then identifies the song from the video it lands on (see 4). So a miss costs a second, not autoplay.

### 2. `/album <name>`

Include the artist (`/album pink floyd dark side of the moon`). A bare title can match a different artist's album of the same name.

**Mixtapes.** Free mixtapes are mostly missing from Deezer and iTunes, so `/album` falls back to MusicBrainz, which has them with track lengths. It is asked last because it is slower and limited to one request per second, so a mixtape takes a few seconds longer to queue. An album whose whole title you typed always beats a partial match from an earlier source (`blue chips` gets the mixtape, not *Blue Chips 7000*).

Deezer gives the album's real tracklist with each track's length. The bot queues every track as its own entry and matches each one to YouTube individually, right before it plays.

This deliberately does **not** look for a YouTube playlist. Playlists for albums are unreliable (wrong order, missing tracks, music videos mixed in); a tracklist plus per-track matching guarantees the right songs in the right order. When two editions match, the standard one wins over deluxe unless you type "deluxe".

### 3. Picking the right upload

The old filter excluded titles by keyword and took the first survivor. Now every search result is scored (`youtube.py`), and because the track is known, **its real duration is the strongest signal**: the upload within a couple of seconds of the album length is the album audio. A music video with a skit, a live cut, or a full-album upload is the wrong length. Auto-generated "Artist - Topic" uploads and "official audio" get a bonus; cover / live / remix / clean / sped up / karaoke / reaction get a penalty unless requested.

### 4. Autoplay from a YouTube link or playlist

For a link, the bot tries in order:

1. YouTube's own music tags on the video (track / artist), present on most label uploads.
2. The video title (and channel name), but only if a catalog lookup confirms it under strict rules: the whole artist and whole title must appear, most of the title must be explained, and the video length must be plausible for the track.

Videos over 15 minutes, non-music categories with weak matches, and anything unconfirmed are treated as "not a song": they play, with no autoplay. For playlists, the first 8 entries are checked and up to 3 identified songs seed autoplay.

### 5. Autoplay recommendations

Last.fm was dropped in December 2026: holding a Last.fm API key now requires a paid Pro subscription. Recommendations now come from two sources, neither of which needs a key:

- **YouTube Music radio (main).** The "up next" queue YouTube Music builds when you press play on a song, fetched with the open-source `ytmusicapi` library. It works song to song, like Last.fm did. Every pick arrives with its YouTube video, so autoplay plays it directly instead of searching YouTube, which is faster and cannot land on the wrong upload. When a pick is a music video and YouTube Music has the plain audio version attached, the audio version is used.
- **Where the radio starts.** YouTube Music's own entry for the song if it has one; otherwise the YouTube video the bot is playing for it. That second option covers songs pulled from streaming services but still on YouTube (J. Cole's "7 Minute Drill": iTunes still knows it, YouTube Music doesn't list it).
- **Deezer artist radio (backup).** Used for a seed only when YouTube Music returns nothing for it (an outage, or a song it can't find). Deezer's own mix of the artist and similar artists: looser, because it works from the artist rather than the song.
- `ytmusicapi` is unofficial, like yt-dlp, and can break when YouTube changes something. Deezer covers the gap, and a `pip install --upgrade ytmusicapi` usually fixes it.
- Albums and playlists seed from up to 3 tracks, interleaved.
- Autoplay never repeats a song already played this session or sitting in the queue.
- When the 25 recommendations run out, it reseeds from the last song played instead of going silent.
- The autoplay embed footer says which source the song came from.
- **YouTube Music also identifies songs** that Deezer and iTunes don't carry (free releases and loosies like Action Bronson's "Heel Toe"). It is asked third, and like iTunes it never settles a bare title with no artist. When it identifies a song, the bot plays that exact YouTube Music track instead of searching YouTube, and YouTube Music also confirms re-uploads of such songs when they are played by link.
- **Songs that exist only as YouTube uploads** (in no streaming catalog, not on YouTube Music either, like "Heel Toe") get one last check: if the YouTube video's title is shaped "Artist - Title", MusicBrainz is asked whether that artist has that song, under the same strict rules as everything else (whole artist, whole title, matching length). MusicBrainz is often busy, so it is retried up to 3 times (waiting 1, 2, then 4 seconds): a busy spell delays the song by a few seconds rather than losing autoplay, and only if all 4 tries fail does the song play without autoplay. Typed text never waits on MusicBrainz, and playlists only use it if the fast checks found nothing.
- **Radio for those songs starts from the video itself.** YouTube Music can build a radio from any YouTube video, so these songs still get song-level picks. In such radios YouTube Music credits re-uploaders as the artist ("Bliss Kids - Action Bronson - Heel Toe"); the bot reads the real artist and title out of the video title instead, drops the seed song from other uploaders, and skips anything over 15 minutes (full-mixtape uploads).

## Other fixes

- **Expired stream URLs.** Stream URLs are fetched right before a song plays (and the next song is prefetched), not at queue time. Long queues and playlists no longer die hours in.
- **Playlists queue quickly.** Entries are listed without fully extracting each video (the old code extracted every one up front). Capped at 200 entries.
- **Nothing blocks the event loop.** Recommendation and recognition calls are async; the old `requests` calls froze the bot while waiting.
- **`/shuffle`, `/remove`, `/bump` error messages** had a trailing comma that turned the text into a tuple.
- **`/skip` into autoplay** no longer posts the next song twice.
- **`/queue`** caps the list at 15 so big queues do not exceed Discord's embed limit.
- **Unplayable videos** are skipped with a message instead of stalling the queue.
- **Wrong arguments** (`/remove abc`) get a usage message.
- `/disconnect` also clears autoplay state so nothing restarts afterwards.

## Behaviour differences to know about

- Autoplay loads in the background after the "Track Queued" embed, so `/play` replies sooner.
- Queued album and autoplay tracks show as `Artist - Title` (no link) until they are about to play.
- Any `http(s)` link is handed to yt-dlp, not just YouTube ones.

## Deploying

The bot is published as a ready-made image, `ghcr.io/guptohkl/discord-bot`, and installed on Unraid from the template in `unraid/`. Your server downloads it like any other container instead of building it.

**How a change gets to the servers.** Push to `main` and GitHub Actions (`.github/workflows/build.yml`) builds the image on GitHub's servers, runs the offline tests inside it, and only if they pass publishes it as `:latest` plus a dated version (`2026.12.16-abc1234`). Every Unraid server running the template then shows "update ready". Watch a run, or see why one failed, in the repo's **Actions** tab; GitHub emails you when one fails. A failed run publishes nothing.

**Installing.** Follow `unraid/SETUP.md`: create a Discord bot, download the template, fill in the form.

**Settings.** All settings live in `config.py`, and each one except the Discord token has a default:

| Setting | Default | If missing or wrong |
|---|---|---|
| `DISCORD_TOKEN` | (none) | The bot does not start; the log says what to fix. A token Discord rejects, or a disabled Message Content Intent, also stops it with a plain explanation. |
| `COMMAND_PREFIX` | `/` (the template suggests `!`) | Blank uses the default. Spaces or more than 5 characters: warning, default used. |
| `MUSICBRAINZ_CONTACT` | (none) | Warning; a placeholder contact is sent to MusicBrainz. |
| `MUSICBRAINZ_APP_NAME`, `MUSICBRAINZ_VERSION` | `DiscordMusicBot`, `2.0` | Not in the template; set them as extra variables if wanted. |

The log lists every setting at startup (the token only as `(set)`).

**Adding a setting later.** Add it to `config.py` with a default, read it from `CONFIG`, and add a matching `<Config>` line to `unraid/discord-music-bot.xml`, in the same commit. The template's `TemplateURL` points at that file, so on each server's next update Unraid adds the new field with its default; existing values are untouched. `tests/test_config.py` fails (and so blocks publishing) if the template and `config.py` disagree. Never rename a setting: Unraid only adds fields, so keep accepting the old name.

**Updating yt-dlp and ytmusicapi.** Both read YouTube's pages and break when YouTube changes them. The container upgrades them every time it starts (`start.sh`), so restarting the container picks up their fixes without a new image. If PyPI can't be reached, it starts with the versions already in the image.

**YouTube's JavaScript checks.** The image includes Deno, a JavaScript engine, and yt-dlp's `yt-dlp-ejs` scripts (pulled in by `yt-dlp[default]`). yt-dlp needs both to pass YouTube's checks the way a browser does. Without them it falls back to imitating phone and headset apps, which YouTube trusts less. `start.sh` upgrades `yt-dlp[default]` rather than plain `yt-dlp`, because each yt-dlp version only accepts its matching `yt-dlp-ejs`. Deno is pinned in `requirements.txt` and only changes when that pin is bumped. It adds roughly 100 MB to the image.

**How songs are played.** yt-dlp does the downloading and pipes the audio into ffmpeg, which turns it into what Discord plays (`YtDlpAudio` in `bot.py`). ffmpeg used to fetch YouTube's links itself, until YouTube started refusing that (measured in December 2026: 0 of 15 tries, against 15 of 15 when yt-dlp downloads). Normally yt-dlp is handed the song details the bot already fetched, so the song starts quickly. If a song still fails within 15 seconds of starting, the bot retries it once with yt-dlp fetching everything from scratch, without posting anything; only a second failure is reported in Discord. When a song ends or is skipped, its yt-dlp download is stopped and its temp file removed.

**Rolling back.** Edit the container and change the Repository to a dated version (`ghcr.io/guptohkl/discord-bot:2026.12.16-abc1234`; the list is on the package page on GitHub). Change it back to `:latest` to resume updates.

**Running a local build.** `docker-compose.yml` still builds and runs the bot from your own copy of the code, for development.

## Tests

**Offline (`python -m pytest`)** - 275 tests, about ten seconds, no network, no token. Deezer, iTunes, MusicBrainz, YouTube Music, YouTube and the Discord voice connection are replaced with fakes that answer in the real response shapes. Covers every command end to end, the matching rules, autoplay, album playback order, stream refresh, failure handling and the fallbacks.

**Live (`--live tests/live`)** - 52 checks against the real services: recognition of 13 messy song queries and 5 albums, each provider on its own, YouTube Music radio and Deezer artist radio, YouTube search shape, that the picked video is within 15 seconds of the real track length, link and playlist handling, and decoding 3 seconds of a real stream through ffmpeg. Run them from your own copy of the code before pushing anything that changes recognition or recommendations.

**Diagnose** - when the bot picks something odd. From your own copy of the code (with the `.venv` active), or inside the running container on Unraid with `docker exec discord-music-bot` in front:

```
python diagnose.py play "creep radiohead"
python diagnose.py album "good kid maad city"
python diagnose.py link "https://www.youtube.com/watch?v=..."
python diagnose.py recs "radiohead creep"
```
Prints the identification, every YouTube candidate with its score, the pick, and the recommendations. `recs` shows the autoplay picks from YouTube Music radio and from the Deezer backup side by side, with links.

**In Discord** - the one part that cannot be automated (real voice):

1. `/play creep radiohead` - plays, embed says *Identified As Radiohead - Creep*, Autoplay ✅.
2. `/queue` - shows Now Playing and an Autoplay Queue.
3. `/skip` - one "Track Skipped" embed, autoplay song starts, no duplicate embed.
4. `/album ok computer` - "Album Queued", 12 tracks; `/queue` shows them in order; `/skip` a few times and confirm each is the right track.
5. `/play <YouTube link to a song>` - Identified, Autoplay ✅. `/play <link to a non-music video>` - plays, Autoplay ❌.
6. `/play <playlist link>` - "Playlist Queued" with an Autoplay line.
7. `/shuffle`, `/bump 2`, `/remove 1`, `/clear`, then `/disconnect`.

## Sped-up audio

discord.py sends a 20 ms packet of audio every 20 ms. If it is held up, it
doesn't skip ahead: it sends the packets it missed back to back, and listeners
hear that stretch sped up. Two things were found and fixed or watched:

- **Every song's start.** discord.py started its clock before the first audio
  existed, then rushed the startup delay out (0.4 s locally, more from
  YouTube). The player now waits for the first audio before starting the song.
- **Anything else** is logged, one line per audible speed-up:

  ```
  [audio 15:40:12] J. Cole - Winter Storm Freestyle: 0.5s played sped up (fell 0.48s behind: waiting for audio 0.48s, bot busy 0.00s)
  ```

  *waiting for audio* means yt-dlp/ffmpeg hadn't delivered yet (a slow or
  stalled download). *bot busy* means the audio was ready but the bot's audio
  thread didn't get to run (the server's CPU busy). Speed-ups heard with no
  such line came from the network between the bot and Discord, or Discord itself.

## Tuning knobs

| Constant | File | Meaning |
|---|---|---|
| `THRESHOLD` (70) | `matching.py` | Minimum score to call text identified. |
| `MAX_SONG_SECONDS` (900) | `metadata.py` | Videos longer than this are never treated as a song. |
| `AUTOPLAY_BUFFER` (2) | `player.py` | Autoplay songs looked up ahead of time. |
| `STREAM_MAX_AGE` (3 h) | `models.py` | Age at which a stream URL is refetched. |
