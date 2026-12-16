"""Live checks against the real services. Run on the server with:

    docker compose run --rm discord-music-bot python -m pytest --live tests/live -v

These confirm what the offline tests cannot: that Deezer / iTunes / MusicBrainz /
YouTube Music / YouTube still answer in the shapes the bot expects, and that a real stream
plays through ffmpeg. No Discord connection is made.
"""
import os
import shutil

import pytest
from dotenv import load_dotenv

import matching
import metadata
import recommend
import youtube
from models import Song, TrackMeta

pytestmark = pytest.mark.live
load_dotenv()

RICK_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"       # a song
ZOO_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"        # "Me at the zoo": not a song
# Any public playlist works; override with LIVE_PLAYLIST_URL if this one goes away.
PLAYLIST_URL = os.getenv("LIVE_PLAYLIST_URL",
                         "https://www.youtube.com/playlist?list=UUuAXFkgsw1L7xaCfnd5JJOw")

TRACK_QUERIES = [
    ("radiohead creep", "radiohead", "creep"),
    ("creep radiohead", "radiohead", "creep"),
    ("Radiohead - Creep", "radiohead", "creep"),
    ("kendrick humble", "kendrick lamar", "humble"),
    ("asap rocky praise the lord", "asap rocky", "praise the lord"),
    ("acdc thunderstruck", "ac dc", "thunderstruck"),
    ("bohemian rhapsody queen lyrics", "queen", "bohemian rhapsody"),
    ("tame impala the less i know the better official audio", "tame impala", "less i know the better"),
    ("kendrik lamar money trees", "kendrick lamar", "money trees"),          # typo
    ("fleetwood mac dreams", "fleetwood mac", "dreams"),
    ("daft punk get lucky", "daft punk", "get lucky"),
]
ALBUM_QUERIES = [
    ("good kid maad city", "kendrick lamar", 12),
    ("pink floyd dark side of the moon", "pink floyd", 9),
    ("rumours fleetwood mac", "fleetwood mac", 11),
    ("radiohead ok computer", "radiohead", 12),
    ("random access memories", "daft punk", 13),
    ("action bronson - dr lecter", "action bronson", 15),       # mixtape: MusicBrainz only
]


@pytest.fixture
async def http():
    h = metadata.Http()
    yield h
    await h.close()


@pytest.fixture
def identifier(http):
    return metadata.Identifier([metadata.Deezer(http), metadata.ITunes(http), recommend.YTMusicRadio(),
                                metadata.MusicBrainz(http)])


@pytest.fixture
def yt():
    return youtube.YouTube()


def assert_track(meta, artist, title, query):
    assert meta is not None, f"not identified: {query!r}"
    assert artist in matching.normalize(meta.artist), f"{query!r} -> {meta}"
    assert title in matching.normalize(meta.title), f"{query!r} -> {meta}"


# ------------------------------------------------------------- recognition
@pytest.mark.parametrize("query, artist, title", TRACK_QUERIES)
async def test_identify_track(identifier, query, artist, title):
    meta = await identifier.identify_track(query)
    assert_track(meta, artist, title, query)
    assert meta.duration, "provider should give a duration"
    print(f"\n  {query!r} -> {meta} [popularity {meta.popularity}]")


@pytest.mark.parametrize("provider_cls", [metadata.Deezer, metadata.ITunes])
async def test_each_provider_alone(http, provider_cls):
    """Both the primary and the fallback must work on their own."""
    ident = metadata.Identifier([provider_cls(http)])
    assert_track(await ident.identify_track("radiohead creep"), "radiohead", "creep", "radiohead creep")
    album = await ident.identify_album("radiohead ok computer")
    assert album and len(album.tracks) >= 12 and all(t.title for t in album.tracks)


@pytest.mark.parametrize("query, artist, title", [
    ("mr brightside", "killers", "mr brightside"),
    ("never gonna give you up", "rick astley", "never gonna give you up"),
    ("creep", "radiohead", "creep"),
    ("bohemian rhapsody", "queen", "bohemian rhapsody"),
])
async def test_title_without_artist_goes_through_youtube(query, artist, title):
    """The full /play path: no artist typed, so YouTube's top result decides."""
    import bot
    try:
        song, meta = await bot.find_song(query)
    finally:
        await bot.http.close()
    assert song is not None, f"nothing found for {query!r}"
    print(f"\n  {query!r} -> video {song.title!r} -> {meta}")
    assert_track(meta, artist, title, query)


async def test_song_only_youtube_music_has(identifier):
    """Seen live: a free release missing from Deezer and iTunes."""
    meta = await identifier.identify_track("action bronson heel toe")
    assert_track(meta, "action bronson", "heel toe", "action bronson heel toe")
    assert meta.source == "ytmusic" and meta.video_id


HEEL_TOE_URL = "https://www.youtube.com/watch?v=lQG7l486SI0"    # a fan re-upload; YouTube only


async def test_youtube_only_song_confirmed_by_musicbrainz(identifier, yt):
    """Seen live: "Heel Toe" is in no streaming catalog; MusicBrainz confirms the title.

    MusicBrainz often answers "busy"; the bot retries 3 times itself, and
    this test adds a few more tries on top so a bad minute doesn't fail it.
    """
    import asyncio
    kind, info = await yt.fetch_url(HEEL_TOE_URL)
    meta = None
    for _ in range(4):
        meta = await identifier.identify_video(info)
        if meta:
            break
        await asyncio.sleep(3)
    assert_track(meta, "action bronson", "heel toe", HEEL_TOE_URL)
    assert meta.source == "musicbrainz" and meta.video_id == "lQG7l486SI0"


async def test_radio_from_a_fan_reupload(ytm_radio):
    seed = TrackMeta("Action Bronson", "Heel Toe", source="musicbrainz", video_id="lQG7l486SI0")
    recs = await ytm_radio.radio(seed)
    print("\n  radio from the re-upload:")
    for r in recs[:10]:
        print(f"    {r}  [{r.duration}s]")
    assert len(recs) >= 10
    assert "bliss kids" not in {matching.normalize(r.artist) for r in recs}
    assert matching.track_key("Action Bronson", "Heel Toe") not in {matching.track_key(r.artist, r.title) for r in recs}


async def test_nonsense_is_not_identified(identifier):
    assert await identifier.identify_track("asdkjhq wlekjzx mcnbqpw") is None


@pytest.mark.parametrize("query, artist, min_tracks", ALBUM_QUERIES)
async def test_identify_album(identifier, query, artist, min_tracks):
    album = await identifier.identify_album(query)
    assert album is not None, f"album not identified: {query!r}"
    assert artist in matching.normalize(album.artist), f"{query!r} -> {album.artist} - {album.title}"
    assert len(album.tracks) >= min_tracks, f"{album.title}: only {len(album.tracks)} tracks"
    assert all(t.duration for t in album.tracks)
    print(f"\n  {query!r} -> {album.artist} - {album.title} ({len(album.tracks)} tracks, {album.source})")


async def test_mixtape_with_a_longer_named_sibling(identifier):
    """ "blue chips" must be the mixtape, not "Blue Chips 7000" or the "1 & 2" compilation."""
    album = await identifier.identify_album("action bronson blue chips")
    assert album is not None
    print(f"\n  -> {album.artist} - {album.title} ({len(album.tracks)} tracks, {album.source})")
    assert matching.normalize(album.title) == "blue chips" and len(album.tracks) >= 10


async def test_mixtape_tracks_are_on_youtube(identifier, yt):
    album = await identifier.identify_album("action bronson - dr lecter")
    found = 0
    for track in album.tracks[:4]:
        cand = await yt.find(track)
        print(f"\n  {track} [{track.duration}s] -> "
              f"{f'{cand.title} | {cand.channel} [{cand.duration}s]' if cand else 'NOT FOUND'}")
        found += bool(cand)
    assert found >= 3


# ------------------------------------------------- autoplay recommendations
@pytest.fixture
def ytm_radio():
    return recommend.YTMusicRadio()


@pytest.mark.parametrize("artist, title", [
    ("Radiohead", "Creep"), ("Kendrick Lamar", "Money Trees"), ("Action Bronson", "Baby Blue"),
])
async def test_youtube_music_radio(ytm_radio, artist, title):
    """The main source: song-to-song radio, every pick with a playable video."""
    recs = await ytm_radio.radio(TrackMeta(artist, title))
    print(f"\n  {artist} - {title}:")
    for r in recs[:8]:
        print(f"    {r}  [{r.duration}s]  https://youtu.be/{r.video_id}")
    assert len(recs) >= 10, f"only {len(recs)} picks"
    assert all(r.video_id and r.artist and r.title for r in recs)
    assert sum(1 for r in recs if r.duration) >= len(recs) * 0.8, "lengths missing"
    assert matching.track_key(artist, title) not in {matching.track_key(r.artist, r.title) for r in recs}


async def test_youtube_music_finds_the_right_song(ytm_radio):
    vid = await ytm_radio.find_video_id(TrackMeta("Radiohead", "Creep"))
    assert vid, "Radiohead - Creep not found on YouTube Music"


async def test_youtube_music_picks_are_playable(ytm_radio, yt):
    """The bot plays radio picks by video ID without searching; check one resolves."""
    recs = await ytm_radio.radio(TrackMeta("Radiohead", "Creep"))
    song = Song(title=str(recs[0]), url=f"https://www.youtube.com/watch?v={recs[0].video_id}")
    await yt.resolve(song)
    assert song.stream_is_fresh()


async def test_radio_for_a_song_pulled_from_streaming(ytm_radio):
    """Seen live: "7 Minute Drill" has no YouTube Music entry; radio comes from its video."""
    seed = TrackMeta("J. Cole", "7 Minute Drill", seed_video_id="4Ykaf5lgHb0")
    recs = await ytm_radio.radio(seed)
    print("\n  7 Minute Drill radio:")
    for r in recs[:8]:
        print(f"    {r}  [{r.duration}s]")
    assert len(recs) >= 10


async def test_deezer_artist_radio(http):
    """The backup source. Needs no key."""
    recs = await metadata.Deezer(http).artist_radio("Radiohead")
    artists = {r.artist for r in recs}
    print(f"\n  {len(recs)} tracks from {sorted(artists)}")
    assert len(recs) >= 10 and len(artists) >= 3


async def test_recommender_end_to_end(http):
    rec = recommend.Recommender(recommend.YTMusicRadio(), fallback=metadata.Deezer(http))
    seeds = [TrackMeta("Kendrick Lamar", "Money Trees"), TrackMeta("Kendrick Lamar", "Swimming Pools (Drank)")]
    recs = await rec.recommendations(seeds)
    keys = [matching.track_key(r.artist, r.title) for r in recs]
    assert len(recs) >= 10 and len(keys) == len(set(keys))


# ------------------------------------------------------------------ YouTube
async def test_youtube_search_returns_durations_and_channels(yt):
    cands = await yt.search("radiohead creep")
    assert len(cands) >= 3
    assert all(c.url.startswith("http") and c.title for c in cands)
    assert sum(1 for c in cands if c.duration) >= 3, "flat search results lack durations"
    assert sum(1 for c in cands if c.channel) >= 3, "flat search results lack channel names"


@pytest.mark.parametrize("query", ["radiohead creep", "kendrick lamar humble", "queen bohemian rhapsody"])
async def test_picked_video_matches_the_real_track_length(identifier, yt, query):
    meta = await identifier.identify_track(query)
    cand = await yt.find(meta)
    assert cand is not None, f"nothing on YouTube for {meta}"
    print(f"\n  {meta} [{meta.duration}s] -> {cand.title} | {cand.channel} [{cand.duration}s]")
    assert abs(cand.duration - meta.duration) <= 15


async def test_album_tracks_resolve_to_matching_videos(identifier, yt):
    album = await identifier.identify_album("radiohead ok computer")
    for track in album.tracks[:3]:
        cand = await yt.find(track)
        assert cand is not None, f"nothing on YouTube for {track}"
        print(f"\n  {track} [{track.duration}s] -> {cand.title} | {cand.channel} [{cand.duration}s]")
        assert abs(cand.duration - track.duration) <= 15


async def test_song_link_is_identified(identifier, yt):
    kind, info = await yt.fetch_url(RICK_URL)
    assert kind == "video" and info.get("url"), "single video should come back fully resolved"
    meta = await identifier.identify_video(info)
    assert_track(meta, "rick astley", "never gonna give you up", RICK_URL)


async def test_non_song_link_is_rejected(identifier, yt):
    kind, info = await yt.fetch_url(ZOO_URL)
    assert kind == "video"
    assert await identifier.identify_video(info) is None


async def test_playlist_link(yt):
    kind, info = await yt.fetch_url(PLAYLIST_URL)
    assert kind == "playlist" and len(info["entries"]) >= 3
    cands = [youtube.Candidate.from_entry(e) for e in info["entries"]]
    assert all(c.url.startswith("http") and c.title for c in cands)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
@pytest.mark.parametrize("fresh", [False, True], ids=["normal start", "retry from scratch"])
@pytest.mark.parametrize("attempt", range(3))
async def test_song_actually_plays(yt, attempt, fresh):
    """The bot's real playback path, minus Discord: yt-dlp downloads the song
    and pipes it into ffmpeg; we read 3 seconds of the audio Discord would get.
    (ffmpeg fetching YouTube's links itself was refused 15 times out of 15.)"""
    import bot
    song = Song(title="Never Gonna Give You Up", url=RICK_URL)
    await yt.resolve(song)
    song.retried = fresh
    source = bot.YtDlpAudio(song)
    try:
        frames = [source.read() for _ in range(150)]
    finally:
        source.cleanup()
    assert all(len(f) == 3840 for f in frames), "audio stopped early: see the yt-dlp error above"
    assert any(any(f) for f in frames), "only silence came through"


def test_yt_dlp_has_its_javascript_runtime():
    """Deno and yt-dlp-ejs present: yt-dlp can pass YouTube's checks properly."""
    import importlib.util
    assert importlib.util.find_spec("yt_dlp_ejs"), "yt-dlp-ejs is not installed"
    assert shutil.which("deno"), "deno is not on PATH"
