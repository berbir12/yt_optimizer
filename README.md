# yt-optimizer

An MCP server that treats every YouTube video as a small experiment: diagnose why it
underperforms, change one thing, measure whether it helped, and remember the result.

**Status:** phase 3. You can diagnose videos, get suggestions, and make changes that can be undone.
Measuring results and the playbook come next.

## Connect your channel

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and a Google account that
owns a YouTube channel.

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project.
2. Under **APIs & Services > Library**, enable all three:
   **YouTube Data API v3**, **YouTube Analytics API** and **YouTube Reporting API**.
3. Configure the OAuth consent screen with user type **External**. Then, under **Audience**,
   select **Publish app** so the publishing status is **In production**. You do not need to
   submit the app for verification when you are its only user.
4. Create an OAuth client of type **Desktop app** and download its JSON file.
5. From this repo, run:

   ```
   uv run yt-optimizer auth --client-secrets path/to/client_secret.json
   ```

   Google warns that the app is unverified. That is expected, because it is your own app.
   Tick every permission checkbox. If your channel is a Brand Account, pick the channel itself.

The command checks each API and creates a report job on your channel that collects thumbnail
impressions and CTR. Rerun just the checks any time with `uv run yt-optimizer check`.

**Run `auth` as early as you can.** YouTube provides impressions from 30 days before the job was
created, and nothing older. The first data takes 1 to 2 days to arrive. Diagnose a video at least
every few weeks, because that is when new data is copied to your computer and YouTube deletes its
files after 30 to 60 days.

### Why "In production"?

In **Testing**, Google expires your login every 7 days. That limit applies only to Testing, so
publishing the app avoids it. If you already logged in while in Testing, publish the app and then
run `auth` once more, because the old login may keep its 7-day limit. An unverified app still shows
the warning screen and is limited to 100 users in total, which does not matter for personal use.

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

Then ask "what's wrong with my last 5 videos?"

| Tool | What it does |
| --- | --- |
| `list_videos` | Recent uploads with basic stats. |
| `diagnose_video` | Names the most likely problem, compared with your own past videos at the same age. |
| `suggest_fixes` | Gives Claude the diagnosis, your best titles and instructions, so it can write suggestions. |
| `apply_change` | Previews or makes one change: title, description, tags, thumbnail or chapters. |
| `rollback_change` | Previews or undoes a change, even weeks later. |

### Changes are safe by default

`apply_change` and `rollback_change` only show a preview unless they are called with
`dry_run=false`. Before every edit, the current title, description, tags and thumbnail are saved
on your computer. If that fails, nothing is changed. No tool can delete anything.

### Shorts work differently

Most Shorts views come from a feed where people swipe instead of clicking, and arrive within a few
days. So Shorts are judged on stay rate (engaged views divided by views) and retention, not CTR, and
suggestions are for your next upload, because an edit afterwards can hardly be measured.

## Develop

```
uv run pytest
```
