#!/bin/sh
# Container entry point.
#
# yt-dlp and ytmusicapi read YouTube's pages, and break when YouTube changes
# them; their fixes ship as new versions. Upgrading them on every start means
# a restart picks up a fix without waiting for a new image. If PyPI can't be
# reached (or takes over 2 minutes), the bot starts with the versions already
# in the image instead of not starting.
#
# "yt-dlp[default]" (not plain yt-dlp) also upgrades yt-dlp-ejs, the script
# yt-dlp runs in Deno to pass YouTube's JavaScript checks. Each yt-dlp version
# only accepts its matching yt-dlp-ejs, so the two must move together.
timeout 120 pip install --upgrade --no-cache-dir --quiet --root-user-action=ignore "yt-dlp[default]" ytmusicapi \
    || echo "[start] Couldn't upgrade yt-dlp / ytmusicapi; using the versions in the image."
exec python -u bot.py
