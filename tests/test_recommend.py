"""Autoplay recommendations: YouTube Music radio, with Deezer artist radio as backup."""
import matching
from models import TrackMeta

CREEP = TrackMeta("Radiohead", "Creep")


def names(recs):
    return [(r.artist, r.title) for r in recs]


# ------------------------------------------------------- YouTube Music radio
async def test_radio_for_a_song(services):
    recs = await services.recommender.recommendations([CREEP])
    assert names(recs) == [("Radiohead", "Karma Police"), ("Radiohead", "No Surprises"),
                           ("Oasis", "Live Forever"), ("The Killers", "Mr. Brightside")]
    assert {r.source for r in recs} == {"ytmusic"}


async def test_picks_carry_their_video_and_length(services):
    recs = await services.recommender.recommendations([CREEP])
    karma = recs[0]
    assert karma.video_id == "karma" and karma.duration == 264


async def test_seed_itself_is_not_recommended(services):
    recs = await services.recommender.recommendations([CREEP])
    assert ("Radiohead", "Creep") not in names(recs)


async def test_music_video_is_swapped_for_its_audio_version(services):
    recs = await services.recommender.recommendations([TrackMeta("Rick Astley", "Never Gonna Give You Up")])
    vogue = next(r for r in recs if r.title == "Vogue")
    assert vogue.video_id == "vogue_audio" and vogue.duration == 316


async def test_seed_with_known_video_skips_the_search(services, ytmusic):
    seed = TrackMeta("Radiohead", "Karma Police", video_id="karma")
    await services.recommender.recommendations([seed])
    assert [c[0] for c in ytmusic.calls] == ["get_watch_playlist"]


async def test_search_must_match_title_and_artist(services, ytmusic):
    # "Creep" by TLC is not on (fake) YouTube Music; Radiohead's Creep must not stand in for it.
    from recommend import YTMusicRadio
    assert await YTMusicRadio(client=ytmusic).find_video_id(TrackMeta("TLC", "Creep")) is None


async def test_multiple_seeds_are_interleaved_and_deduped(services):
    seeds = [TrackMeta("Radiohead", "Karma Police"), TrackMeta("Radiohead", "No Surprises")]
    recs = names(await services.recommender.recommendations(seeds))
    assert recs[:2] == [("Radiohead", "Creep"), ("Radiohead", "Paranoid Android")]
    assert recs.count(("Radiohead", "Creep")) == 1
    assert ("Tame Impala", "The Less I Know The Better") in recs


async def test_exclude_removes_already_played(services):
    exclude = {matching.track_key("Radiohead", "Karma Police")}
    recs = names(await services.recommender.recommendations([CREEP], exclude=exclude))
    assert ("Radiohead", "Karma Police") not in recs and len(recs) == 3


async def test_no_lastfm_and_no_keys_anywhere(services, http):
    await services.recommender.recommendations([CREEP, TrackMeta("Kendrick Lamar", "HUMBLE.")])
    assert not [u for u, _ in http.calls if "audioscrobbler" in u]


# ------------------------------------------------------- Deezer backup
async def test_song_without_radio_uses_deezer_artist_radio(services):
    recs = await services.recommender.recommendations([TrackMeta("Kendrick Lamar", "HUMBLE.")])
    assert recs and {r.artist for r in recs} <= {"Kendrick Lamar", "A$AP Rocky"}
    assert {r.source for r in recs} == {"deezer"}
    assert ("Kendrick Lamar", "HUMBLE.") not in names(recs)


async def test_youtube_music_down_uses_deezer(services, ytmusic, capsys):
    ytmusic.down = True
    recs = await services.recommender.recommendations([CREEP])
    assert recs and {r.artist for r in recs} <= {"Radiohead", "Oasis", "Queen"}
    assert "ytmusic failed" in capsys.readouterr().out


async def test_song_unknown_to_youtube_music_uses_deezer(services):
    recs = await services.recommender.recommendations([TrackMeta("Queen", "Some Deep Cut")])
    assert recs == [] or {r.source for r in recs} == {"deezer"}


async def test_both_sources_empty_returns_nothing(services):
    assert await services.recommender.recommendations([TrackMeta("Nobody", "Nothing")]) == []


async def test_deezer_down_too_returns_nothing_without_crashing(services, ytmusic, http):
    ytmusic.down = True
    http.deezer_down = True
    assert await services.recommender.recommendations([CREEP]) == []


async def test_deezer_artist_must_match_exactly(services):
    # "Radio" must not match "Radiohead"
    import metadata
    assert await metadata.Deezer(services.identifier.providers[0].http).artist_radio("Radio") == []


# ------------------------------------------------------- helpers
def test_length_parsing():
    from recommend import _seconds
    assert _seconds("3:58") == 238 and _seconds("1:02:03") == 3723
    assert _seconds(None) is None and _seconds("LIVE") is None



# ------------------------------------------- radio started from a fan re-upload
HEEL_TOE_SEED = TrackMeta("Action Bronson", "Heel Toe", source="musicbrainz", video_id="heeltoe_reupload")


async def test_reupload_radio_credits_the_real_artist(services):
    recs = names(await services.recommender.recommendations([HEEL_TOE_SEED]))
    assert ("Action Bronson", "Beautiful Music") in recs          # "Mark Orr" was the uploader
    assert ("Action Bronson", "Larry Csonka") in recs             # "dsadkin" was the uploader
    assert ("Radiohead", "Karma Police") in recs                  # catalog songs untouched
    assert not {"Bliss Kids", "Mark Orr", "dsadkin"} & {a for a, _ in recs}


async def test_reupload_radio_skips_the_seed_song_from_other_uploaders(services):
    from recommend import YTMusicRadio
    radio = YTMusicRadio(client=services.recommender.primary._client)
    assert ("Action Bronson", "Heel Toe") not in names(await radio.radio(HEEL_TOE_SEED))


async def test_reupload_radio_skips_full_albums(services):
    recs = await services.recommender.recommendations([HEEL_TOE_SEED])
    assert all(r.duration <= 15 * 60 for r in recs)
    assert not [r for r in recs if "Full Mixtape" in r.title]


async def test_catalog_song_titles_with_dashes_are_not_split(services):
    recs = names(await services.recommender.recommendations([HEEL_TOE_SEED]))
    assert ("Radiohead", "Creep - Acoustic") in recs              # not artist "Creep"


async def test_seed_video_is_used_without_searching(services, ytmusic):
    await services.recommender.recommendations([HEEL_TOE_SEED])
    assert [c[0] for c in ytmusic.calls] == ["get_watch_playlist"]


def test_split_artist_title():
    import matching
    assert matching.split_artist_title("Action Bronson - Heel Toe") == ("Action Bronson", "Heel Toe")
    assert matching.split_artist_title("Action Bronson   Beautiful Music") == ("Action Bronson", "Beautiful Music")
    assert matching.split_artist_title("Heel Toe") is None
    assert matching.split_artist_title("Creep (Live - 1993)") is None



# ------------------- song pulled from streaming, still on YouTube (seen live: "7 Minute Drill")
async def test_radio_falls_back_to_the_video_being_played(services, ytmusic):
    seed = TrackMeta("Kendrick Lamar", "Money Trees", source="itunes", seed_video_id="moneytrees")
    recs = await services.recommender.recommendations([seed])
    assert recs and {r.source for r in recs} == {"ytmusic"}
    assert ("Tame Impala", "The Less I Know The Better") in names(recs)
    assert ("Kendrick Lamar", "Money Trees") not in names(recs)
    assert [c[0] for c in ytmusic.calls] == ["search", "get_watch_playlist"]   # name first, then video


async def test_youtube_music_entry_beats_the_played_video(services, ytmusic):
    seed = TrackMeta("Radiohead", "Creep", seed_video_id="creep_mv")
    await services.recommender.recommendations([seed])
    assert ("get_watch_playlist", (), {"videoId": "creep_topic", "limit": 26}) in ytmusic.calls


async def test_no_name_match_and_no_video_still_uses_deezer(services):
    recs = await services.recommender.recommendations([TrackMeta("Kendrick Lamar", "Money Trees")])
    assert recs and {r.source for r in recs} == {"deezer"}
