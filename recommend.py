"""Autoplay recommendations.

Primary:  YouTube Music radio, the "up next" queue YouTube Music builds when
          you press play on a song. Song-to-song like Last.fm was, no key, and
          every pick already comes with a playable YouTube video.
Backup:   Deezer artist radio, used only when YouTube Music returns nothing for
          a seed (outage, or a song it can't find). Artist-level, no key.

Replaces lastfm.py: since December 2026 Last.fm requires a paid Pro
subscription for API keys.
"""
from __future__ import annotations

import asyncio
import re

import matching
from models import TrackMeta

_MUSIC_VIDEO = "MUSIC_VIDEO_TYPE_OMV"       # an official music video (intros, skits)
_SONG = "MUSIC_VIDEO_TYPE_ATV"              # a catalog song ("art track")
MAX_PICK_SECONDS = 15 * 60                  # longer radio picks are mixes / full albums


def _seconds(text) -> int | None:
    """ "3:58" / "1:02:03" -> seconds."""
    if not text or not re.fullmatch(r"\d+(:\d{1,2})+", str(text)):
        return None
    total = 0
    for part in str(text).split(":"):
        total = total * 60 + int(part)
    return total or None


def _artist(item) -> str:
    """First real artist on a ytmusicapi item ("Song" / "Video" labels are not artists)."""
    for a in item.get("artists") or []:
        name = (a or {}).get("name")
        if name and (a.get("id") or name.lower() not in {"song", "video", "single", "ep"}):
            return name
    return ""


class YTMusicRadio:
    """YouTube Music via the unofficial ytmusicapi library.

    Two jobs: autoplay radio, and song recognition. As a recognition source
    (after Deezer and iTunes) it knows tracks the streaming catalogs don't
    carry, such as free mixtape and loosie releases.

    ytmusicapi is synchronous and fetches a visitor ID when it is created, so
    the client is built lazily, on a worker thread, on first use. `client`
    can be injected (tests use a fake).
    """
    name = "ytmusic"
    has_popularity = False       # so a bare title ("heel toe") is never settled here

    def __init__(self, client=None):
        self._client = client
        self._lock = asyncio.Lock()

    async def _call(self, method, *args, **kwargs):
        async with self._lock:          # one request at a time; it's a scraper, be polite
            if self._client is None:
                from ytmusicapi import YTMusic
                self._client = await asyncio.to_thread(YTMusic)
            return await asyncio.to_thread(getattr(self._client, method), *args, **kwargs)

    # -- recognition (same interface as metadata.Deezer / metadata.ITunes) ----
    async def search_tracks(self, query, limit=10) -> list[TrackMeta]:
        results = await self._call("search", query, filter="songs", limit=limit)
        out = []
        for r in results or []:
            artist, title, vid = _artist(r), r.get("title"), r.get("videoId")
            if artist and title and vid:
                out.append(TrackMeta(artist=artist, title=title, album=(r.get("album") or {}).get("name"),
                                     duration=r.get("duration_seconds") or _seconds(r.get("duration")),
                                     source="ytmusic", video_id=vid))
        return out

    async def search_albums(self, query, limit=10):
        return []                # albums come from Deezer / iTunes / MusicBrainz

    async def album_tracks(self, ref):
        return []

    # -- radio ------------------------------------------------------------------
    async def find_video_id(self, seed: TrackMeta) -> str | None:
        """Where to start the radio for a track identified elsewhere.

        1. A video YouTube Music already gave us for it.
        2. YouTube Music's own entry for the song, looked up by name.
        3. The YouTube video the bot is playing for it. Catches songs pulled
           from streaming services (no YouTube Music entry) that are still
           on YouTube, e.g. J. Cole's "7 Minute Drill".
        """
        if seed.video_id:
            return seed.video_id
        songs = await self.search_tracks(f"{seed.artist} {seed.title}", limit=5)
        for _, ms, item in matching.rank(f"{seed.artist} {seed.title}", songs):
            if ms.title_cov >= 0.99 and ms.artist_cov > 0:
                return item.video_id
        return seed.seed_video_id

    async def radio(self, seed: TrackMeta, limit=25) -> list[TrackMeta]:
        video_id = await self.find_video_id(seed)
        if not video_id:
            print(f"[recs] {seed} not found on YouTube Music")
            return []
        data = await self._call("get_watch_playlist", videoId=video_id, limit=limit + 1)
        recs = []
        seed_key = matching.track_key(seed.artist, seed.title)
        for track in (data or {}).get("tracks") or []:
            meta = track_from_watch(track)
            if not meta or meta.video_id == video_id:
                continue                # the seed itself leads the queue
            if matching.track_key(meta.artist, meta.title) == seed_key:
                continue                # the same song from another uploader
            if meta.duration and meta.duration > MAX_PICK_SECONDS:
                continue
            recs.append(meta)
        return recs[:limit]


def track_from_watch(track: dict) -> TrackMeta | None:
    """One entry of a YouTube Music radio queue -> TrackMeta (None if unusable)."""
    # A music video often has the plain audio version attached; prefer it.
    if track.get("videoType") == _MUSIC_VIDEO and (track.get("counterpart") or {}).get("videoId"):
        track = {**track, "videoId": track["counterpart"]["videoId"],
                 "length": track["counterpart"].get("length") or track.get("length")}
    artist, title, vid = _artist(track), track.get("title"), track.get("videoId")
    if not (title and vid):
        return None
    if track.get("videoType") not in (_SONG, _MUSIC_VIDEO):
        # A fan re-upload: YouTube Music credits the uploader ("Bliss Kids") and
        # the real artist is in the title ("Action Bronson - Heel Toe").
        parsed = matching.split_artist_title(title)
        if parsed:
            artist, title = parsed
    if not artist:
        return None
    return TrackMeta(artist=artist, title=title, duration=_seconds(track.get("length")),
                     album=(track.get("album") or {}).get("name"), source="ytmusic", video_id=vid)


class Recommender:
    """Recommendations from a primary source, with a backup per seed."""

    def __init__(self, primary, fallback=None):
        self.primary = primary
        self.fallback = fallback

    async def recommendations_for(self, seed: TrackMeta, limit=25) -> list[TrackMeta]:
        try:
            recs = await self.primary.radio(seed, limit)
        except Exception as e:
            print(f"[recs] {self.primary.name} failed: {e.__class__.__name__}: {e}")
            recs = []
        if recs:
            print(f"[recs] {len(recs)} tracks from {self.primary.name} radio for {seed}")
            return recs
        if not self.fallback:
            return []
        try:
            recs = await self.fallback.artist_radio(seed.artist, limit)
        except Exception as e:
            print(f"[recs] {self.fallback.name} failed: {e.__class__.__name__}: {e}")
            return []
        print(f"[recs] {len(recs)} tracks from {self.fallback.name} artist radio for {seed.artist}")
        return recs

    async def recommendations(self, seeds: list[TrackMeta], limit=25,
                              exclude: set[str] | None = None) -> list[TrackMeta]:
        """Recommendations for one or more seed tracks.

        With several seeds (an album, a playlist) the lists are interleaved
        so the result reflects all of them, then de-duplicated. `exclude`
        holds track keys that must not come back (already played / queued).
        """
        seen = set(exclude or ())
        seen.update(matching.track_key(s.artist, s.title) for s in seeds)
        lists = [await self.recommendations_for(seed, limit) for seed in seeds]
        merged = []
        for i in range(max((len(l) for l in lists), default=0)):
            for l in lists:
                if i < len(l):
                    key = matching.track_key(l[i].artist, l[i].title)
                    if key not in seen:
                        seen.add(key)
                        merged.append(l[i])
        return merged[:limit]
