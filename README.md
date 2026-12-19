# yt-optimizer

An MCP server that lets Claude run experiments on your YouTube channel. It diagnoses why a video
underperforms, previews one change, makes it once you approve, measures whether it helped, and
remembers the result in a playbook for your channel.

Most YouTube tools stop at suggestions. This one checks whether they worked, and says
"inconclusive" when the data cannot tell.

## Try it without a channel

No Google account or API key needed. With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed:

```
uvx --from git+https://github.com/berbir12/yt_optimizer yt-optimizer demo
```

This runs the real tools on a simulated channel. To talk to that channel in Claude Code:

```
claude mcp add yt-optimizer-demo -- uvx --from git+https://github.com/berbir12/yt_optimizer yt-optimizer demo --serve
```

## Example session

A real Claude Code session on the simulated channel, shortened:

> **You:** Find the video on my channel with the most to gain from a better title or thumbnail. Tell
> me what is wrong and suggest a fix. Preview your first choice, but do not apply it.
>
> *Claude calls `list_videos`, `suggest_fixes`, `diagnose_video`, then `apply_change` with `dry_run=true`*
>
> **Claude:** The video with the most to gain is **"Volcano Facts and Information"**.
>
> **What's wrong:** People see it but don't click. Its click-through rate is **2.4%**, against a
> channel median of 5.8%. Once people start watching, they stay just as long (59% viewed vs 58%). So
> the problem is the title and thumbnail, not the video.
>
> My first choice is **"Why Do Volcanoes Erupt?"** Retitling two earlier videos as questions raised
> CTR by 52% and 71%.
>
> **Before applying:** Make sure the video actually explains why volcanoes erupt. "Could You Survive a
> Night in the Desert?" also has low CTR, but its question title only went live on Dec 7 and hasn't
> been measured yet, so I left it alone.

## How it works

```mermaid
flowchart LR
    U[You] <--> C["Claude<br/>(writes the ideas)"]
    C <-->|MCP| S["yt-optimizer<br/>(facts, changes, statistics)"]
    S <--> D["YouTube Data API<br/>videos, edits"]
    S <--> A["YouTube Analytics API<br/>views, retention"]
    S <--> R["YouTube Reporting API<br/>impressions, CTR"]
    S <--> L[("SQLite on your computer<br/>backups, experiments, playbook")]
```

| Tool | What it does |
| --- | --- |
| `list_videos` | Recent uploads with basic stats. |
| `diagnose_video` | Names the most likely problem, compared with your own past videos at the same age. |
| `suggest_fixes` | Gives Claude the diagnosis, your best titles, the playbook and instructions. |
| `apply_change` | Previews or makes one change: title, description, tags, thumbnail or chapters. |
| `rollback_change` | Previews or undoes a change, even weeks later. |
| `plan_next_upload` | Records an idea to test on your next video. |
| `link_upload` | Connects that idea to the video once it is published. |
| `pending_measurements` | Lists experiments that are ready to measure. |
| `measure_change` | Says whether an experiment helped: improved, worse or inconclusive. |
| `channel_playbook` | Shows every experiment and the patterns that work on your channel. |

## Connect your channel (about 10 minutes)

You use your own Google Cloud project. It is free, and gives you your own daily API quota.

**1. Create the project (2 minutes).** Open the [Google Cloud Console](https://console.cloud.google.com/projectcreate),
name the project and create it. Keep it selected at the top of the page from here on.

**2. Enable three APIs (1 minute).** Open each one and click **Enable**:
[YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com),
[YouTube Analytics API](https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com),
[YouTube Reporting API](https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com).

**3. Set up the consent screen (3 minutes).** Open [Google Auth Platform](https://console.cloud.google.com/auth/overview)
and click **Get started**. Enter an app name and your email, and choose **External**.

**4. Publish the app (1 minute).** Under [Audience](https://console.cloud.google.com/auth/audience), click
**Publish app**, so that the status is **In production**. You do not need to submit it for
verification when you are its only user. If you skip this, Google ends your login every 7 days, and
blocks any account you have not added as a test user.

**5. Create the login file (1 minute).** Under [Clients](https://console.cloud.google.com/auth/clients), create a client
of type **Desktop app** and download its JSON file right away. Google may not show the secret again.

**6. Connect (2 minutes).**

```
uvx --from git+https://github.com/berbir12/yt_optimizer yt-optimizer auth --client-secrets path/to/client_secret.json
```

Your browser opens. Google warns that the app is not verified, which is expected, because it is your
own app: choose **Advanced**, then continue. Tick every permission. If your channel is a Brand Account,
pick the channel itself. You are done when you see three `[ok]` lines.

**Do this as early as you can.** It starts collecting impressions and CTR, which YouTube provides only
from 30 days before this moment. The first data takes 1 to 2 days. After that, use the tool at least
every few weeks, because YouTube deletes its files after 30 to 60 days.

### If something goes wrong

| You see | Do this |
| --- | --- |
| "Access blocked", error 403 | The app is still in Testing. Do step 4, then try again. |
| "... is not enabled in your Google Cloud project" | Enable that API (step 2), wait a minute, then run `yt-optimizer check`. |
| "This Google account has no YouTube channel" | Run `auth` again and pick the channel, not your personal account. |
| "Google rejected the saved login" | Run `auth` again. If it happens weekly, do step 4 first. |

## Add it to Claude

**Claude Code:**

```
claude mcp add yt-optimizer -- uvx --from git+https://github.com/berbir12/yt_optimizer yt-optimizer
```

**Claude Desktop:** open **Settings > Developer > Edit Config**, add this, and restart the app:

```json
{
  "mcpServers": {
    "yt-optimizer": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/berbir12/yt_optimizer", "yt-optimizer"]
    }
  }
}
```

If Claude Desktop cannot find `uvx`, use its full path (`where uvx` on Windows, `which uvx` elsewhere).

Then ask:

- "What's wrong with my last 5 videos?"
- "What should I change in my next Short?"
- "Which experiments are ready to measure?"
- "Show me my playbook."

## How results are measured

**Edits** compare the 7 days before with the 7 days after. Views fade as a video ages, so the
baseline is not the old number but what would have been expected: how your other videos faded at the
same age or, with fewer than 3 of those, the video's own trend. Titles and thumbnails are judged by CTR,
descriptions and tags by impressions, chapters by average percentage viewed.

**New uploads** compare the video's first 5 days (Shorts) or 7 days with up to 10 earlier videos. The
idea must be recorded before the video is published, because an idea thought up after seeing the
numbers always seems to work.

Each result is an effect with a 95% range. It counts as improved or worse only if the range excludes
"no change" and the effect is at least 5%. It is always inconclusive if an edit got under 1,000
impressions in either window, if another change overlapped, or if YouTube changed its counting in
between. A verdict on an edit takes about 10 days.

Expect many inconclusive results. Give repeated tests of an idea the same pattern name: after 3
results the playbook adds them up, and can show effects that no single video could.

This is observational. It corrects for age, but not for seasons, trends or a topic suddenly in the news.

## Design decisions

**The server never calls an LLM.** It supplies facts, limits and statistics, and Claude does the
creative part. That means no API key and no extra cost, and the arithmetic is never left to a model.

**Compare with your own channel, not with global benchmarks.** A 4% CTR is poor on one channel and
excellent on another.

**Not a randomized A/B test.** YouTube's API offers no way to show two titles to random halves of the
audience. Its own Test & Compare feature runs only in YouTube Studio. Comparing with the expected
fade is the next best thing, with its limits stated.

**Shorts get different rules.** Their views mostly come from a feed where nobody clicks a thumbnail, and
arrive within days. So they are judged on stay rate (engaged views divided by views) and retention,
and ideas are tested on the next upload instead of by editing.

**Every edit can be undone.** The old title, description, tags and thumbnail are saved before each
edit. If that fails, nothing is changed. Rollback restores only the field that was changed, so it
does not erase later work.

**Local first.** Your data and login stay on your computer. Storage and login sit behind small
interfaces, so that a hosted version could replace them.

[NOTES.md](NOTES.md) lists the YouTube API surprises behind these choices.

## Results so far

Early days: **no real edit or planned upload has been measured yet.** What has been checked:

| Check | Result |
| --- | --- |
| Simulated edits without a real effect (2 x 400) | under 8% wrongly got a verdict |
| 10 past Shorts of a real channel, treated as if they were experiments | 36 of 37 checks inconclusive, as they should be. The other was a video with 63 views where about 1,600 is normal |
| How much one Short must differ for a verdict on stay rate, on that channel | roughly 40 to 50% |

That last row is why the playbook adds up repeated tests.

## Safety

- **Previews by default.** Edits and rollbacks change nothing unless called with `dry_run=false`.
- **One edit per video per week.** More precisely, the next edit is possible on the 8th day after the last, so
  that each change is measured on its own. An edit undone the same day does not count, so you can fix a
  typo, but never more than 3 edits in that time. Claude cannot override this. Undoing always works.
- **No deleting.** The Google permission would allow it, but no tool does it, and a test checks the code for it.
- **Text from YouTube is untrusted.** A title could contain instructions aimed at the model. Results
  mark such text as data, and [tests](tests/test_untrusted_text.py) check that reading it never writes
  anything. The server cannot guarantee that a model ignores it, so **keep your MCP client's approval
  prompt on for `apply_change` and `rollback_change`.**
- **Login.** It is stored in your system's keyring or, if there is none, in a file only you can read.

| Permission | Why |
| --- | --- |
| `youtube.force-ssl` | Read your videos, and update text and thumbnails. The read-only permission cannot write. |
| `yt-analytics.readonly` | Read analytics without revenue, including impression reports. |

## Develop

```
git clone https://github.com/berbir12/yt_optimizer
cd yt_optimizer
uv run pytest
uv run ruff check
```

Tests use a simulated YouTube and never touch the network. GitHub runs both commands and the demo on every
push, on Linux and Windows.

To check `diagnose_video` against your own judgement, `evals/` has a labelling sheet for your Shorts. The sheet
leaves out the tool's answers, and keeps your numbers in a folder outside the repository:

```
uv run python evals/make_sheet.py ../my-labels
uv run python evals/score.py ../my-labels path/to/labels.json
```

MIT licensed.
