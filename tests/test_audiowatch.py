"""The speed-up detector, driven by a copy of discord.py's packet timing.

discord.py's AudioPlayer reads a packet, sends it, then sleeps so that packet
N goes out at start + 20 ms * (N + 1). When it's held up it doesn't skip: it
sends the backlog with no sleep in between, which listeners hear sped up.
`simulate` replays that loop on a fake clock.
"""
import inspect
import re

import discord.player

import audiowatch
from audiowatch import AudioWatch

DELAY = 0.020


def simulate(packets, *, read_time=lambda n: 0.0, busy=lambda n: 0.0, resume_at=(), reconnect_at=()):
    """Run discord.py's timing for `packets` reads; returns what was logged.

    read_time(n): how long read n waits for audio.  busy(n): how long the audio
    thread is held up before read n.  resume_at: discord.py restarts its
    schedule just before read n (resuming from pause).  reconnect_at: it
    restarts it just after read n (after reconnecting to voice).
    """
    t = [0.0]
    logs = []
    watch = AudioWatch("Song", clock=lambda: t[0], log=logs.append, wall=lambda fmt: "12:00:00")
    start, loops = t[0], 0
    for n in range(packets):
        t[0] += busy(n)
        if n in resume_at:
            loops, start = 0, t[0]
        watch.before_read()
        t[0] += read_time(n)
        watch.after_read()
        if n in reconnect_at:
            loops, start = 0, t[0]
        loops += 1
        next_time = start + DELAY * loops
        t[0] += max(0, DELAY + (next_time - t[0]))     # discord.py's sleep
    watch.close()
    return logs


def report(line):
    """(seconds sped up, seconds behind, waiting, busy) from a log line."""
    return tuple(float(x) for x in re.findall(r"([\d.]+)s", line))


def test_our_copy_of_discords_timing_is_current():
    # If discord.py changes how it paces packets, the simulation above (and the
    # detector) need another look.
    src = inspect.getsource(discord.player.AudioPlayer._do_run)
    assert "next_time = self._start + self.DELAY * self.loops" in src
    assert "delay = max(0, self.DELAY + (next_time - time.perf_counter()))" in src


def test_smooth_playback_logs_nothing():
    assert simulate(3000, read_time=lambda n: 0.001 if n % 7 else 0.004) == []


def test_slow_start_is_reported_as_waiting_for_audio():
    # What happened before the fix: yt-dlp took ~1 s to start.
    logs = simulate(500, read_time=lambda n: 1.0 if n == 0 else 0.0)
    assert len(logs) == 1 and logs[0].startswith("[audio 12:00:00] Song: ")
    sped_up, behind, waiting, busy = report(logs[0])
    assert 0.9 <= sped_up <= 1.05 and 0.9 <= waiting <= 1.0 and busy == 0


def test_download_stall_mid_song_is_waiting_for_audio():
    logs = simulate(1000, read_time=lambda n: 0.5 if n == 400 else 0.0)
    assert len(logs) == 1
    sped_up, behind, waiting, busy = report(logs[0])
    assert 0.45 <= sped_up <= 0.55 and 0.45 <= waiting <= 0.5 and busy == 0


def test_held_up_audio_thread_is_bot_busy():
    logs = simulate(1000, busy=lambda n: 0.3 if n == 400 else 0.0)
    assert len(logs) == 1
    sped_up, behind, waiting, busy = report(logs[0])
    assert 0.25 <= sped_up <= 0.35 and 0.28 <= busy <= 0.3 and waiting == 0


def test_brief_hiccups_that_catch_up_at_once_are_not_reported():
    # 40 ms late every 10 packets: two packets rushed each time, not audible.
    assert simulate(1000, busy=lambda n: 0.04 if 200 <= n < 400 and n % 10 == 0 else 0.0) == []


def test_blips_too_small_to_hear_are_not_reported():
    assert simulate(1000, read_time=lambda n: 0.05 if n == 300 else 0.0) == []


def test_pause_is_not_a_speed_up():
    assert simulate(600, busy=lambda n: 10.0 if n == 300 else 0.0, resume_at={300}) == []


def test_short_reconnect_where_discord_restarts_its_clock_is_not_a_speed_up():
    assert simulate(600, busy=lambda n: 1.5 if n == 300 else 0.0, reconnect_at={300}) == []


def test_song_ending_mid_catch_up_still_reports():
    logs = simulate(30, read_time=lambda n: 2.0 if n == 0 else 0.0)
    assert len(logs) == 1
    sped_up, behind, waiting, busy = report(logs[0])
    assert 0.5 <= sped_up <= 0.6 and behind > 1.9


def test_report_threshold_is_audible_scale():
    assert 0.05 <= audiowatch.REPORT <= 0.25
