"""Spots the moments a song is played sped up, and says why.

discord.py sends one 20 ms packet of audio every 20 ms. If it is held up for
a moment, it doesn't skip ahead: it sends the packets it "missed" back to back
to get back on schedule, and listeners hear that stretch played fast.

It can be held up two ways, and the fix differs:
  * waiting for audio:  yt-dlp/ffmpeg hadn't delivered the next packet yet
                        (a slow download, or a song that's slow to start)
  * bot busy:           the audio was ready but discord.py's audio thread
                        didn't get to run (the CPU or Python busy with
                        something else, like looking up the next song)

AudioWatch is told when each read() starts and ends, and prints one line per
speed-up worth hearing (0.1 s or more).
"""
import time

PACKET = 0.020          # seconds of audio per packet / per read()
RUSHED = 0.010          # a packet sent less than this after the last one was rushed
REPORT = 0.10           # report speed-ups of at least this much audio
PAUSE = 3.0             # a gap this long is a pause (discord.py restarts its schedule)
SETTLE = 10             # this many on-time packets while "behind" = discord.py restarted its schedule


class AudioWatch:
    def __init__(self, title, *, clock=time.perf_counter, log=print, wall=time.strftime):
        self.title, self._clock, self._log, self._wall = title, clock, log, wall
        self._prev_start = self._read_time = None
        self._first_gap = True
        self._reset()

    def _reset(self):
        self.behind = 0.0               # how far behind discord.py's schedule we are
        self._peak = self._waiting = self._busy = 0.0
        self._rushed = self._on_time = 0

    def before_read(self):
        now = self._clock()
        prev, self._prev_start = self._prev_start, now
        if prev is None:
            return
        gap = now - prev
        if gap > PAUSE:                 # paused, or reconnecting: not a speed-up
            self._finish()
            self._reset()
            self._first_gap = True      # discord.py restarts with the same double wait
            return
        late = gap - PACKET             # how much longer than one packet this round took
        if self._first_gap:
            # discord.py waits two packets' time after its first packet, then one
            # per packet: so only time beyond that first double wait is lateness.
            late -= PACKET
            self._first_gap = False
        if late > 0:
            waiting = min(late, self._read_time or 0.0)
            self._waiting += waiting
            self._busy += late - waiting
        self.behind = max(0.0, self.behind + late)
        self._peak = max(self._peak, self.behind)
        if gap < RUSHED:
            self._rushed += 1
            self._on_time = 0
        elif self.behind > PACKET:
            self._on_time += 1
            if self._on_time >= SETTLE:  # discord.py started a fresh schedule instead of catching up
                self._finish()
                self._reset()
        if self.behind <= PACKET / 2 and self._peak:
            self._finish()
            self._reset()

    def after_read(self):
        if self._prev_start is not None:
            self._read_time = self._clock() - self._prev_start

    def _finish(self):
        """Report the episode just ended, if listeners would have heard it."""
        sped_up = self._rushed * PACKET
        if sped_up >= REPORT:
            self._log(f"[audio {self._wall('%H:%M:%S')}] {self.title}: {sped_up:.1f}s played sped up "
                      f"(fell {self._peak:.2f}s behind: waiting for audio {self._waiting:.2f}s, "
                      f"bot busy {self._busy:.2f}s)")

    def close(self):
        """The song ended or was skipped: report anything still in progress."""
        self._finish()
        self._reset()
