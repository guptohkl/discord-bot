# Setting up the music bot on Unraid

About 15 minutes. You need your own Discord bot: two servers can't share one bot's token.

## 1. Create your Discord bot

1. Go to https://discord.com/developers/applications and click **New Application**. Any name works; that's the name people will see.
2. Open the **Bot** page on the left.
   - Click **Reset Token**, then **Copy**. This is your bot token. Discord only shows it once, so paste it somewhere safe for step 3. Treat it like a password: anyone with it can run your bot.
   - Scroll to **Privileged Gateway Intents**, turn on **Message Content Intent**, and click **Save Changes**. The bot reads chat commands like `!play`; without this switch Discord won't let it, and the bot stops at startup with a message saying so.
3. Open **OAuth2** on the left, then **URL Generator**.
   - Under **Scopes**, tick **bot**.
   - Under **Bot Permissions**, tick: View Channels, Send Messages, Embed Links, Read Message History, Connect, Speak.
   - Copy the URL at the bottom, open it in your browser, pick your Discord server and click **Authorize**. The bot appears in your server's member list, offline until step 3 below.

## 2. Add the template to Unraid

In Unraid, open the terminal (the `>_` icon at the top right) and paste:

```
wget -O /boot/config/plugins/dockerMan/templates-user/my-discord-music-bot.xml https://raw.githubusercontent.com/guptohkl/discord-bot/main/unraid/discord-music-bot.xml
```

This downloads the template into the folder where Unraid keeps your own container templates. Nothing runs yet.

## 3. Create the container

1. **Docker** tab → **Add Container** → in the **Template** dropdown, pick **discord-music-bot** (under User templates).
2. Fill in the form:
   - **Discord bot token**: the token from step 1. Required.
   - **Command prefix**: what commands start with. `!` means `!play`, `!skip`, and so on.
   - **MusicBrainz contact**: your email. MusicBrainz, one of the music databases the bot uses, asks every app for a contact. Optional, but the log will remind you.
3. Click **Apply**. Unraid downloads the bot and starts it.

## 4. Check it started

**Docker** tab → click the bot's icon → **Logs**. You should see lines starting `[config]` listing your settings (the token shows only as `(set)`), then `... has connected to Discord!`. In Discord, join a voice channel and type `!play` plus a song (with your prefix).

If something's wrong, the log says what in plain English:

| Log says | Fix |
|---|---|
| `DISCORD_TOKEN is not set` | Edit the container and paste the token. |
| `Discord rejected DISCORD_TOKEN` | Copy the token again (Bot page → Reset Token), edit the container, paste it. |
| `... Message Content Intent is off` | Step 1.2: turn on Message Content Intent and save, then restart the container. |
| `WARNING: ...` | The bot is running; the warning says what it used instead. Fix when convenient. |

To change a setting later: **Docker** tab → the bot's icon → **Edit**.

## Updates

When a new version is published, the Docker tab shows **update ready** next to the bot, like any other container (after **Check for Updates**, or automatically if Unraid's Docker update notifications are on in Settings → Notifications). Click it to update.

If an update adds a new setting, it appears in the bot's Edit form after the update, already filled with a working default. Your existing settings aren't changed.
