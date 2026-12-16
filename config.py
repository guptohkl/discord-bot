"""Every setting the bot reads, with its default and its check, in one place.

Each setting comes from an environment variable: the Unraid template's form
fields, or .env / docker-compose when run by hand. Rules:

* Every setting except the Discord token has a default, so an older template
  that lacks a newer setting still works (Unraid adds new template fields to
  existing installs on their next update; until then the default applies).
* Bad or missing values that the bot can work around produce a WARNING in the
  log and fall back to the default.
* Only a missing Discord token stops the bot, with an ERROR saying what to fix.

To add a setting: add a Setting below (with a default), read it through
`load()`, and add a matching <Config> to unraid/discord-music-bot.xml if users
should see it. tests/test_config.py fails if the two get out of step.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class Setting:
    env: str
    default: str | None
    description: str
    required: bool = False
    secret: bool = False
    in_template: bool = True
    check: Callable[[str], str | None] | None = None   # returns a problem, or None if fine


def _check_prefix(value: str) -> str | None:
    if any(c.isspace() for c in value):
        return "it contains a space"
    if len(value) > 5:
        return "it is longer than 5 characters"
    return None


def _check_token(value: str) -> str | None:
    # Real bot tokens are ~70 characters with two dots. Only a hint: Discord
    # itself is the judge, and a rejected token gets its own clear message.
    if len(value) < 50 or value.count(".") != 2:
        return "it doesn't look like a bot token (copy it again from the Bot page of the Discord developer portal)"
    return None


def _check_contact(value: str) -> str | None:
    if "@" not in value and "://" not in value:
        return "MusicBrainz expects an email address or a website"
    return None


SETTINGS = [
    Setting("DISCORD_TOKEN", None, "Your bot's token from the Discord developer portal.",
            required=True, secret=True, check=_check_token),
    Setting("COMMAND_PREFIX", "/", "What commands start with, e.g. ! for !play.",
            check=_check_prefix),
    Setting("MUSICBRAINZ_CONTACT", None, "An email (or website) MusicBrainz can reach you at. "
            "MusicBrainz asks every app using it for one.", check=_check_contact),
    Setting("MUSICBRAINZ_APP_NAME", "DiscordMusicBot", "Name the bot gives MusicBrainz.", in_template=False),
    Setting("MUSICBRAINZ_VERSION", "2.0", "Version the bot gives MusicBrainz.", in_template=False),
]

# Settings that used to exist. Still being set is harmless; the log says so once.
RETIRED = {
    "LASTFM_API_KEY": "Last.fm was replaced by YouTube Music in December 2026",
}

_PLACEHOLDER_CONTACT = "noreply@example.com"


@dataclass
class Config:
    values: dict[str, str | None]
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def token(self) -> str | None:
        return self.values["DISCORD_TOKEN"]

    @property
    def prefix(self) -> str:
        return self.values["COMMAND_PREFIX"]

    @property
    def musicbrainz_user_agent(self) -> str:
        contact = self.values["MUSICBRAINZ_CONTACT"] or _PLACEHOLDER_CONTACT
        return f"{self.values['MUSICBRAINZ_APP_NAME']}/{self.values['MUSICBRAINZ_VERSION']} ( {contact} )"

    @property
    def ok(self) -> bool:
        return not self.errors


def _clean(raw: str | None) -> str | None:
    """Trim whitespace and stray quotes (easy to paste into a form by accident)."""
    if raw is None:
        return None
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value or None


def load(env: dict | None = None) -> Config:
    """Read every setting. Never raises and never exits: problems are collected."""
    env = os.environ if env is None else env
    cfg = Config(values={})
    for s in SETTINGS:
        value = _clean(env.get(s.env))
        if value is None:
            if s.required:
                cfg.errors.append(f"{s.env} is not set. {s.description} The bot can't start without it.")
            elif s.default is None:
                cfg.warnings.append(f"{s.env} is not set. {s.description}")
            cfg.values[s.env] = s.default
            continue
        problem = s.check(value) if s.check else None
        if problem and not s.required and s.default is not None:
            cfg.warnings.append(f"{s.env} is ignored because {problem}; using the default ({s.default!r}).")
            value = s.default
        elif problem:
            cfg.warnings.append(f"{s.env} may be wrong: {problem}.")
        cfg.values[s.env] = value
    for name, why in RETIRED.items():
        if _clean(env.get(name)):
            cfg.warnings.append(f"{name} is no longer used ({why}). It can be removed.")
    return cfg


def report(cfg: Config, out: Callable[[str], None] = print) -> bool:
    """Log the settings (secrets hidden) and any problems. True if the bot can start."""
    for s in SETTINGS:
        value = cfg.values.get(s.env)
        if s.secret:
            shown = "(set)" if value else "(not set)"
        elif value is None:
            shown = "(not set)"
        else:
            shown = repr(value)
        out(f"[config] {s.env:<22} {shown}")
    for w in cfg.warnings:
        out(f"[config] WARNING: {w}")
    for e in cfg.errors:
        out(f"[config] ERROR: {e}")
    return cfg.ok
