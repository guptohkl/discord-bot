"""Settings: defaults, warnings, the hard stop, and the Unraid template staying in step with the code."""
import os
import xml.etree.ElementTree as ET

import discord
import pytest

import config

# A fake token with the right shape (long, two dots) for the settings checks. Built
# at runtime and starting with FAKE so secret scanners don't mistake it for a real one.
TOKEN = ".".join(["FAKE" + "x" * 20, "fake00", "y" * 30])
TEMPLATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "unraid", "discord-music-bot.xml")


def load(**env):
    return config.load({k: v for k, v in env.items() if v is not None})


# ------------------------------------------------------------------ defaults
def test_only_the_token_is_needed():
    cfg = load(DISCORD_TOKEN=TOKEN)
    assert cfg.ok and cfg.token == TOKEN and cfg.prefix == "/"
    assert cfg.musicbrainz_user_agent == "DiscordMusicBot/2.0 ( noreply@example.com )"


def test_every_setting_but_the_token_has_a_default_or_is_optional():
    for s in config.SETTINGS:
        assert s.required or s.default is not None or s.env == "MUSICBRAINZ_CONTACT", s.env
    assert [s.env for s in config.SETTINGS if s.required] == ["DISCORD_TOKEN"]


def test_blank_field_means_default():
    # Unraid passes an emptied form field as an empty variable.
    cfg = load(DISCORD_TOKEN=TOKEN, COMMAND_PREFIX="   ")
    assert cfg.prefix == "/" and cfg.ok
    assert not [w for w in cfg.warnings if "COMMAND_PREFIX" in w]


# ------------------------------------------------------------------ hard stop
def test_missing_token_stops_the_bot():
    cfg = load(COMMAND_PREFIX="!")
    assert not cfg.ok
    assert cfg.errors == ["DISCORD_TOKEN is not set. Your bot's token from the Discord developer portal. "
                          "The bot can't start without it."]


def test_odd_looking_token_warns_but_still_tries():
    cfg = load(DISCORD_TOKEN="hello")
    assert cfg.ok and any("doesn't look like a bot token" in w for w in cfg.warnings)


def test_pasted_quotes_and_spaces_are_trimmed():
    cfg = load(DISCORD_TOKEN=f'  "{TOKEN}" ', COMMAND_PREFIX="'!'")
    assert cfg.token == TOKEN and cfg.prefix == "!"


# ------------------------------------------------------------------ warnings
@pytest.mark.parametrize("bad, why", [("p l", "contains a space"), ("!!!!!!", "longer than 5")])
def test_bad_prefix_warns_and_uses_default(bad, why):
    cfg = load(DISCORD_TOKEN=TOKEN, COMMAND_PREFIX=bad)
    assert cfg.ok and cfg.prefix == "/"
    assert any(why in w and "using the default ('/')" in w for w in cfg.warnings)


def test_good_prefix_is_used():
    assert load(DISCORD_TOKEN=TOKEN, COMMAND_PREFIX="!").prefix == "!"
    assert load(DISCORD_TOKEN=TOKEN, COMMAND_PREFIX="mb!").prefix == "mb!"


def test_missing_contact_reminds_once():
    cfg = load(DISCORD_TOKEN=TOKEN)
    assert [w for w in cfg.warnings if "MUSICBRAINZ_CONTACT" in w] == [
        "MUSICBRAINZ_CONTACT is not set. An email (or website) MusicBrainz can reach you at. "
        "MusicBrainz asks every app using it for one."]


def test_contact_is_used_in_the_user_agent():
    cfg = load(DISCORD_TOKEN=TOKEN, MUSICBRAINZ_CONTACT="me@example.org", MUSICBRAINZ_APP_NAME="BIGCHINA")
    assert cfg.musicbrainz_user_agent == "BIGCHINA/2.0 ( me@example.org )"
    assert not [w for w in cfg.warnings if "CONTACT" in w]


def test_retired_setting_is_mentioned_not_fatal():
    cfg = load(DISCORD_TOKEN=TOKEN, LASTFM_API_KEY="abc")
    assert cfg.ok and any("LASTFM_API_KEY is no longer used" in w for w in cfg.warnings)


def test_report_hides_the_token_and_says_if_it_can_start():
    lines = []
    assert config.report(load(DISCORD_TOKEN=TOKEN), lines.append) is True
    text = "\n".join(lines)
    assert TOKEN not in text and "DISCORD_TOKEN          (set)" in text and "COMMAND_PREFIX         '/'" in text
    lines.clear()
    assert config.report(load(), lines.append) is False
    assert any(line.startswith("[config] ERROR: DISCORD_TOKEN is not set") for line in lines)


# ------------------------------------------------------------------ startup
def test_startup_without_token_exits_with_a_reason(botmod, monkeypatch, capsys):
    monkeypatch.setattr(botmod, "CONFIG", load())
    monkeypatch.setattr(botmod.bot, "run", lambda token: pytest.fail("must not connect"))
    with pytest.raises(SystemExit) as exit_info:
        botmod.main()
    assert exit_info.value.code == 1
    assert "DISCORD_TOKEN is not set" in capsys.readouterr().out


@pytest.mark.parametrize("error, says", [
    (discord.LoginFailure("Improper token has been passed."), "Discord rejected DISCORD_TOKEN"),
    (discord.PrivilegedIntentsRequired(None), "Message Content Intent"),
])
def test_discord_refusals_get_plain_explanations(botmod, monkeypatch, capsys, error, says):
    monkeypatch.setattr(botmod, "CONFIG", load(DISCORD_TOKEN=TOKEN))

    def refuse(token):
        assert token == TOKEN
        raise error
    monkeypatch.setattr(botmod.bot, "run", refuse)
    with pytest.raises(SystemExit) as exit_info:
        botmod.main()
    assert exit_info.value.code == 1 and says in capsys.readouterr().out


async def test_prefix_setting_reaches_help_and_usage(botmod, monkeypatch):
    from conftest import FakeCtx
    from discord.ext import commands
    monkeypatch.setattr(botmod, "CONFIG", load(DISCORD_TOKEN=TOKEN, COMMAND_PREFIX="!"))
    ctx = FakeCtx()
    await botmod.bot.get_command("help").callback(ctx)
    assert "!play <song/url>" in [f.name for f in ctx.last.fields] and ctx.last.footer.text == "Use ! before each command"
    ctx.command = botmod.bot.get_command("bump")
    await botmod.on_command_error(ctx, commands.BadArgument("x"))
    assert "`!bump <position>`" in ctx.last.description


# ------------------------------------------------------------------ the Unraid template
def template():
    root = ET.parse(TEMPLATE).getroot()
    return root, {c.get("Target"): c for c in root.findall("Config")}


def test_template_and_code_list_the_same_settings():
    _, fields = template()
    shown = {s.env for s in config.SETTINGS if s.in_template}
    assert set(fields) == shown, "unraid/discord-music-bot.xml and config.SETTINGS are out of step"


def test_template_fields_match_the_code_rules():
    _, fields = template()
    settings = {s.env: s for s in config.SETTINGS}
    for env, field in fields.items():
        s = settings[env]
        assert field.get("Required") == ("true" if s.required else "false"), env
        assert field.get("Mask") == ("true" if s.secret else "false"), env
        default = field.get("Default")
        if default and s.check:
            assert s.check(default) is None, f"template default for {env} fails its own check"
        assert (field.text or "") == (default or ""), f"{env}: prefilled value should equal its default"


def test_template_points_at_this_repo_and_image():
    root, _ = template()
    url = root.findtext("TemplateURL")
    assert url == "https://raw.githubusercontent.com/guptohkl/discord-bot/main/unraid/discord-music-bot.xml"
    assert root.findtext("Repository") == "ghcr.io/guptohkl/discord-bot:latest"


def test_template_icon_is_the_transparent_png_in_this_repo():
    import struct
    root, _ = template()
    assert root.findtext("Icon") == "https://raw.githubusercontent.com/guptohkl/discord-bot/main/unraid/icon.png"
    with open(os.path.join(os.path.dirname(TEMPLATE), "icon.png"), "rb") as f:
        head = f.read(29)
    assert head[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    width, height, _, colour_type = struct.unpack(">IIBB", head[16:26])
    assert width == height, "icon should be square"
    assert colour_type == 6, "icon must have an alpha channel (RGBA), or Unraid shows a solid background"
