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
    """YouTube Music radio via the unofficial ytmusicapi library.

    ytmusicapi is synchronous and fetches a visitor ID when it is created, so
    the client is built lazily, on a worker thread, on first use. `client`
    can be injected (tests use a fake).
    """
    name = "ytmusic"

    def __init__(self, client=None):
        self._client = client
        self._lock = asyncio.Lock()

    async def _call(self, method, *args, **kwargs):
        async with self._lock:          # one request at a time; it's a scraper, be polite
            if self._client is None:
                from ytmusicapi import YTMusic
                self._client = await asyncio.to_thread(YTMusic)
            return await asyncio.to_thread(getattr(self._client, method), *args, **kwargs)

    async def find_video_id(self, seed: TrackMeta) -> str | None:
        """The YouTube Music song entry for a track we identified elsewhere."""
        if seed.video_id:
            return seed.video_id
        results = await self._call("search", f"{seed.artist} {seed.title}", filter="songs", limit=5)
        songs = [r for r in results or [] if r.get("videoId") and r.get("title")]
        for _, ms, item in matching.rank(f"{seed.artist} {seed.title}", songs,
                                         artist=_artist, title=lambda r: r["title"]):
            if ms.title_cov >= 0.99 and ms.artist_cov > 0:
                return item["videoId"]
        return None

    async def radio(self, seed: TrackMeta, limit=25) -> list[TrackMeta]:
        video_id = await self.find_video_id(seed)
        if not video_id:
            print(f"[recs] {seed} not found on YouTube Music")
            return []
        data = await self._call("get_watch_playlist", videoId=video_id, limit=limit + 1)
        recs = []
        for track in (data or {}).get("tracks") or []:
            # A music video often has the plain audio version attached; prefer it.
            if track.get("videoType") == _MUSIC_VIDEO and (track.get("counterpart") or {}).get("videoId"):
                track = {**track, "videoId": track["counterpart"]["videoId"],
                         "length": track["counterpart"].get("length") or track.get("length")}
            artist, title, vid = _artist(track), track.get("title"), track.get("videoId")
            if not (artist and title and vid) or vid == video_id:
                continue                # the seed itself leads the queue
            recs.append(TrackMeta(artist=artist, title=title, duration=_seconds(track.get("length")),
                                  album=(track.get("album") or {}).get("name"),
                                  source="ytmusic", video_id=vid))
        return recs[:limit]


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
