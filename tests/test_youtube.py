"""Choosing which YouTube upload to play, and the yt-dlp wrapper."""
import json
import os
import shutil
import subprocess
import sys
import time
import pytest

import youtube
from models import Candidate, Song, TrackMeta


def c(title, channel="", duration=None):
    return Candidate(url=f"https://www.youtube.com/watch?v={title}", title=title,
                     channel=channel, duration=duration)


CREEP = TrackMeta("Radiohead", "Creep", duration=238)


def test_duration_match_beats_music_video_and_live():
    cands = [c("Radiohead - Creep (Official Music Video)", "Radiohead", 290),
             c("Radiohead - Creep (Live at Glastonbury)", "BBC", 271),
             c("Radiohead - Creep (Lyrics)", "LyricChannel", 238)]
    assert youtube.pick_best(cands, meta=CREEP).title == "Radiohead - Creep (Lyrics)"


def test_topic_channel_preferred():
    cands = [c("Radiohead - Creep (Official Music Video)", "Radiohead", 239),
             c("Creep", "Radiohead - Topic", 238)]
    assert youtube.pick_best(cands, meta=CREEP).channel == "Radiohead - Topic"


@pytest.mark.parametrize("bad", ["Radiohead - Creep (Cover)", "Radiohead - Creep (Clean)",
                                 "Radiohead - Creep (Clean Version)", "Radiohead - Creep [Censored]",
                                 "Radiohead - Creep (Edited)",
                                 "Radiohead - Creep (Karaoke)", "Radiohead - Creep sped up",
                                 "Radiohead - Creep (Remix)", "Radiohead Creep REACTION"])
def test_wrong_versions_lose_even_when_listed_first(bad):
    cands = [c(bad, "Someone", 238), c("Radiohead - Creep", "Radiohead", 240)]
    assert youtube.pick_best(cands, meta=CREEP).title == "Radiohead - Creep"


def test_requested_version_is_not_penalised():
    meta = TrackMeta("Radiohead", "Creep (Acoustic)", duration=259)
    cands = [c("Radiohead - Creep", "Radiohead", 238), c("Radiohead - Creep (Acoustic)", "Radiohead", 259)]
    assert youtube.pick_best(cands, meta=meta).title == "Radiohead - Creep (Acoustic)"


def test_live_in_song_name_is_fine():
    meta = TrackMeta("Oasis", "Live Forever", duration=276)
    assert youtube.pick_best([c("Oasis - Live Forever", "Oasis", 276)], meta=meta) is not None


def test_full_album_upload_is_not_picked_for_a_track():
    meta = TrackMeta("Radiohead", "Karma Police", duration=264)
    cands = [c("Radiohead - OK Computer (Full Album) Karma Police", "x", 3200),
             c("Radiohead - Karma Police", "Radiohead", 264)]
    assert youtube.pick_best(cands, meta=meta).duration == 264


def test_returns_none_when_nothing_contains_the_title():
    cands = [c("Kendrick Lamar - HUMBLE.", "Kendrick", 177)]
    assert youtube.pick_best(cands, meta=CREEP) is None
    assert youtube.pick_best([], meta=CREEP) is None


def test_missing_durations_do_not_crash():
    cands = [c("Radiohead - Creep", "Radiohead", None)]
    assert youtube.pick_best(cands, meta=CREEP) is not None
    assert youtube.pick_best(cands, meta=TrackMeta("Radiohead", "Creep")) is not None


def test_raw_query_keeps_youtube_order_but_avoids_junk():
    cands = [c("Some Song (Clean Version)", "x", 200), c("Some Song (Official Music Video)", "x", 230),
             c("Some Song (Lyrics)", "x", 200)]
    assert youtube.pick_best(cands, query="some song").title == "Some Song (Lyrics)"
    # ...unless the junk word is what was asked for
    assert youtube.pick_best(cands, query="some song clean version").title == "Some Song (Clean Version)"


def test_raw_query_long_video_only_when_asked():
    cands = [c("lofi hip hop radio", "Lofi Girl", 7200), c("lofi hip hop song", "x", 180)]
    assert youtube.pick_best(cands, query="lofi hip hop").duration == 180
    assert youtube.pick_best(cands, query="lofi hip hop radio").duration == 7200


def test_is_url():
    assert youtube.is_url("https://youtu.be/abc")
    assert youtube.is_url("http://youtube.com/watch?v=abc")
    assert not youtube.is_url("radiohead creep")
    assert not youtube.is_url("https is a protocol")


def test_candidate_from_entry_variants():
    assert Candidate.from_entry({"id": "abc", "title": "T", "uploader": "U", "duration": 12.0}) == \
        Candidate("https://www.youtube.com/watch?v=abc", "T", "U", 12)
    assert Candidate.from_entry({"id": "abc", "url": "abc", "title": "T"}).url.endswith("v=abc")


# ------------------------------------------------------------ yt-dlp wrapper
async def test_search_is_flat_and_returns_candidates(services, yt_backend):
    cands = await services.youtube.search("radiohead creep")
    assert yt_backend.calls == [("ytsearch6:radiohead creep", True)]
    assert cands and all(isinstance(x, Candidate) and x.duration for x in cands)


async def test_find_picks_the_album_audio(services):
    cand = await services.youtube.find(CREEP)
    assert cand.url.endswith("creep_topic")


async def test_fetch_url_distinguishes_video_and_playlist(services):
    kind, info = await services.youtube.fetch_url("https://www.youtube.com/watch?v=rick")
    assert kind == "video" and info["url"].startswith("https://stream.example/")
    kind, info = await services.youtube.fetch_url("https://www.youtube.com/playlist?list=PLmusic")
    assert kind == "playlist" and len(info["entries"]) == 5


async def test_resolve_sets_stream_url(services):
    song = Song(title="x", url="https://www.youtube.com/watch?v=karma")
    assert not song.stream_is_fresh()
    await services.youtube.resolve(song)
    assert song.stream_is_fresh() and song.duration == 264 and song.title == "Radiohead - Karma Police"


def test_real_ytdlp_options_build():
    """The option dicts must be accepted by the installed yt-dlp."""
    import yt_dlp
    for flat in (True, False):
        opts = dict(youtube._BASE_OPTS)
        opts.update({"extract_flat": "in_playlist"} if flat else {"noplaylist": True})
        with yt_dlp.YoutubeDL(opts):
            pass



def test_video_id_of():
    assert youtube.video_id_of("https://www.youtube.com/watch?v=4Ykaf5lgHb0") == "4Ykaf5lgHb0"
    assert youtube.video_id_of("https://youtu.be/4Ykaf5lgHb0?t=3") == "4Ykaf5lgHb0"
    assert youtube.video_id_of("https://www.youtube.com/watch?list=PLx&v=4Ykaf5lgHb0") == "4Ykaf5lgHb0"
    assert youtube.video_id_of(None) is None and youtube.video_id_of("not a url") is None



# ------------------------------------------------------- playback: yt-dlp -> ffmpeg
REAL_POPEN = subprocess.Popen
FAKE_INFO = {"id": "karma", "format_id": "251", "url": "https://stream.example/karma", "title": "Karma Police"}


def fake_wav_writer(seconds=2):
    """A stand-in for yt-dlp: writes a WAV file of silence to stdout."""
    code = ("import io,sys,wave;b=io.BytesIO();w=wave.open(b,'wb');w.setnchannels(2);w.setsampwidth(2);"
            f"w.setframerate(48000);w.writeframes(bytes(48000*4*{seconds}));w.close();"
            "sys.stdout.buffer.write(b.getvalue())")
    return [sys.executable, "-c", code]


async def test_resolve_keeps_the_full_result_for_yt_dlp(services):
    song = Song(title="x", url="https://www.youtube.com/watch?v=karma")
    await services.youtube.resolve(song)
    assert song.info["id"] == "karma" and song.info["url"] == song.stream_url


def test_normal_start_hands_yt_dlp_the_details_already_fetched(monkeypatch):
    seen = {}

    def fake_popen(cmd, **kw):
        seen["cmd"] = cmd
        with open(cmd[cmd.index("--load-info-json") + 1]) as f:
            seen["info"] = json.load(f)
        return REAL_POPEN([sys.executable, "-c", "pass"], stdout=subprocess.PIPE)
    monkeypatch.setattr(youtube.subprocess, "Popen", fake_popen)
    song = Song(title="Karma Police", url="https://www.youtube.com/watch?v=karma", info=FAKE_INFO)
    proc, path = youtube.open_stream(song)
    youtube.close_stream(proc, path)
    cmd = seen["cmd"]
    assert cmd[1:3] == ["-m", "yt_dlp"] and cmd[cmd.index("-f") + 1] == "251"
    assert cmd[cmd.index("-o") + 1] == "-" and song.url not in cmd
    assert seen["info"] == FAKE_INFO
    assert not os.path.exists(path)                               # temp file tidied up


def test_retry_makes_yt_dlp_fetch_from_scratch(monkeypatch):
    seen = {}
    monkeypatch.setattr(youtube.subprocess, "Popen",
                        lambda cmd, **kw: seen.setdefault("cmd", cmd) and
                        REAL_POPEN([sys.executable, "-c", "pass"], stdout=subprocess.PIPE))
    song = Song(title="x", url="https://www.youtube.com/watch?v=karma", info=FAKE_INFO)
    proc, path = youtube.open_stream(song, fresh=True)
    youtube.close_stream(proc, path)
    assert path is None and "--load-info-json" not in seen["cmd"]
    assert seen["cmd"][-1] == song.url and seen["cmd"][seen["cmd"].index("-f") + 1] == "bestaudio/best"


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


@needs_ffmpeg
def test_discord_gets_audio_through_the_pipe(botmod, monkeypatch):
    monkeypatch.setattr(youtube, "stream_command", lambda args, fmt: fake_wav_writer(2))
    song = Song(title="x", url="https://www.youtube.com/watch?v=karma", info=FAKE_INFO)
    source = botmod.YtDlpAudio(song)
    try:
        frames = [source.read() for _ in range(50)]               # 1 second of Discord audio
    finally:
        source.cleanup()
    assert all(len(f) == 3840 for f in frames)                    # 20 ms of 48 kHz stereo PCM each


ENDLESS_AUDIO = [sys.executable, "-c",
                 "import struct,sys\n"
                 "h=b'RIFF'+struct.pack('<I',0xFFFFFFF0)+b'WAVEfmt '+struct.pack('<IHHIIHH',16,1,2,48000,192000,4,16)"
                 "+b'data'+struct.pack('<I',0xFFFFFFC0)\n"
                 "sys.stdout.buffer.write(h)\n"
                 "while True: sys.stdout.buffer.write(bytes(65536))"]


@needs_ffmpeg
@pytest.mark.parametrize("round_", range(4))
def test_skipping_mid_song_is_instant_and_quiet(botmod, monkeypatch, round_):
    # Seen live: skipping while ffmpeg still had audio queued left discord.py's
    # feeding thread stuck, the skip took 2 s, and the thread printed a traceback;
    # then on Python 3.14, a BrokenPipeError from that thread closing the pipe.
    import threading
    import time
    errors = []
    monkeypatch.setattr(threading, "excepthook", lambda a: errors.append(a.exc_value))
    # Seen live too: "Exception ignored while finalizing file ... BrokenPipeError",
    # from audio left in the pipe to the stopped ffmpeg. Python reports those here.
    monkeypatch.setattr(sys, "unraisablehook", lambda u: errors.append(u.exc_value))
    monkeypatch.setattr(youtube, "stream_command", lambda args, fmt: ENDLESS_AUDIO)
    source = botmod.YtDlpAudio(Song(title="x", url="https://www.youtube.com/watch?v=x", info=FAKE_INFO))
    source.read()
    time.sleep(0.3)                                    # Discord stops reading: ffmpeg's output backs up
    assert source._pipe_writer_thread is None          # no Python thread between yt-dlp and ffmpeg
    started = time.monotonic()
    source.cleanup()
    assert time.monotonic() - started < 1.0, "skip waited on a stuck thread"
    del source
    import gc
    gc.collect()                                       # when leftover pipes would complain
    time.sleep(0.2)
    assert errors == []


@needs_ffmpeg
def test_skipping_stops_the_yt_dlp_download(botmod, monkeypatch):
    # A download that never ends, like a long song being skipped part way.
    endless = [sys.executable, "-c", "import sys\nwhile True: sys.stdout.buffer.write(bytes(65536))"]
    monkeypatch.setattr(youtube, "stream_command", lambda args, fmt: endless)
    song = Song(title="x", url="https://www.youtube.com/watch?v=karma", info=FAKE_INFO)
    source = botmod.YtDlpAudio(song)
    proc, path = source._ytdlp, source._info_path
    source.read()                                                 # playing
    source.cleanup()
    assert proc.poll() is not None, "yt-dlp is still running after the song ended"
    assert not os.path.exists(path)
    source.cleanup()                                              # a second cleanup is harmless


def test_skipping_stops_yt_dlp_before_ffmpeg(botmod, monkeypatch):
    # Seen live: stopping ffmpeg first left yt-dlp writing into a dead pipe for
    # a moment, and it printed "ERROR: unable to write data: Broken pipe".
    order = []
    monkeypatch.setattr(youtube, "stream_command", lambda args, fmt: ENDLESS_AUDIO)
    real_close = youtube.close_stream
    monkeypatch.setattr(youtube, "close_stream",
                        lambda proc, path: (order.append("yt-dlp"), real_close(proc, path)))
    source = botmod.YtDlpAudio(Song(title="x", url="https://www.youtube.com/watch?v=x", info=FAKE_INFO))
    ffmpeg = source._process
    source.read()
    real_kill = ffmpeg.kill
    monkeypatch.setattr(ffmpeg, "kill", lambda: (order.append("ffmpeg"), real_kill()))
    source.cleanup()
    assert order[:2] == ["yt-dlp", "ffmpeg"]
    source.cleanup()                                   # discord.py may call it again: harmless


def test_yt_dlp_is_not_hit_by_ctrl_c(monkeypatch):
    # Ctrl+C goes to the bot, which stops yt-dlp itself; otherwise yt-dlp also
    # got it and printed "ERROR: Interrupted by user".
    seen = {}
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: seen.update(kw) or object())
    youtube.open_stream(Song(title="x", url="https://www.youtube.com/watch?v=x"), fresh=True)
    assert seen.get("start_new_session") is True


@needs_ffmpeg
def test_priming_waits_for_the_first_audio_and_hands_it_over_first(botmod, monkeypatch):
    # discord.py starts its clock at play(); audio still on its way then is
    # rushed out afterwards, and the song's start sounds sped up.
    monkeypatch.setattr(youtube, "stream_command", lambda args, fmt: [
        sys.executable, "-c", "import time; time.sleep(0.5); exec(" + repr(ENDLESS_AUDIO[2]) + ")"])
    logs = []
    source = botmod.YtDlpAudio(Song(title="Slow Starter", url="https://www.youtube.com/watch?v=x", info=FAKE_INFO))
    source._watch._log = logs.append
    try:
        source.prime()                                     # waits out the slow start
        source.prime()                                     # harmless if called again
        started = time.perf_counter()
        frames = []
        for n in range(100):                               # play 2 s at Discord's pace
            frames.append(source.read())
            time.sleep(max(0, started + 0.02 * (n + 1) - time.perf_counter()))
    finally:
        source.cleanup()
    assert all(len(f) == 3840 for f in frames)
    assert logs == []                                      # no sped-up start


@needs_ffmpeg
def test_unprimed_slow_start_is_logged_as_a_speed_up(botmod, monkeypatch):
    monkeypatch.setattr(youtube, "stream_command", lambda args, fmt: [
        sys.executable, "-c", "import time; time.sleep(0.5); exec(" + repr(ENDLESS_AUDIO[2]) + ")"])
    logs = []
    source = botmod.YtDlpAudio(Song(title="Slow Starter", url="https://www.youtube.com/watch?v=x", info=FAKE_INFO))
    source._watch._log = logs.append
    start, loops = time.perf_counter(), 0
    try:
        for _ in range(100):                               # discord.py's loop, as it really paces
            source.read()
            loops += 1
            time.sleep(max(0, 0.02 + (start + 0.02 * loops - time.perf_counter())))
    finally:
        source.cleanup()
    assert len(logs) == 1 and "Slow Starter" in logs[0] and "waiting for audio" in logs[0]


def test_image_has_a_javascript_runtime_for_yt_dlp():
    # Without Deno and yt-dlp-ejs, yt-dlp falls back to clients whose links
    # YouTube refuses at random (seen live: 403s on c=VISIONOS links).
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "requirements.txt")) as f:
        reqs = f.read().splitlines()
    assert any(r.startswith("deno==") for r in reqs)
    assert any(r.startswith("yt-dlp[default]==") for r in reqs)
    with open(os.path.join(root, "start.sh")) as f:
        assert '"yt-dlp[default]"' in f.read(), "start.sh must upgrade yt-dlp together with yt-dlp-ejs"
