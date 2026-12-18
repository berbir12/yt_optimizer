# yt-optimizer

An MCP server that treats every YouTube video as a small experiment: diagnose why it
underperforms, change one thing, measure whether it helped, and remember the result.

**Status:** phase 1. You can connect a channel and list its videos.

## Connect your channel

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and a Google account that
owns a YouTube channel.

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project.
2. Under **APIs & Services > Library**, enable all three:
   **YouTube Data API v3**, **YouTube Analytics API** and **YouTube Reporting API**.
3. Configure the OAuth consent screen with user type **External**, and add the Google account
   that owns your channel as a **test user**.
4. Create an OAuth client of type **Desktop app** and download its JSON file.
5. From this repo, run:

   ```
   uv run yt-optimizer auth --client-secrets path/to/client_secret.json
   ```

   Google warns that the app is unverified. That is expected, because it is your own app.
   Tick every permission checkbox. If your channel is a Brand Account, pick the channel itself.

The command ends by checking each API. Rerun that part any time with `uv run yt-optimizer check`.

While the consent screen's publishing status is **Testing**, Google expires the login after
7 days, and you need to run `auth` again.

## Permissions

| Scope | Why |
| --- | --- |
| `youtube.force-ssl` | Read your videos, and later update metadata and thumbnails. The read-only scope cannot write. |
| `yt-analytics.readonly` | Read non-monetary analytics, including impression reports. |

The login is stored in your OS keyring, or in an owner-only file if there is no keyring.

## Use it from Claude Code

```
claude mcp add yt-optimizer -- uv run --directory /path/to/this/repo yt-optimizer
```

## Develop

```
uv run pytest
```
