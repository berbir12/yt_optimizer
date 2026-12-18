# API notes

Things that behaved differently than expected. Doc findings are from 2026-12-18.

## Impressions and CTR are not in the Analytics query API

`reports.query` has views, average view duration, average percentage viewed and retention, but
no documented thumbnail impressions or CTR. Those are in the bulk **YouTube Reporting API**,
added on 2026-01-15, as the `channel_reach_basic_a1` report: `date`, `channel_id`, `video_id`,
`video_thumbnail_impressions`, `video_thumbnail_impressions_ctr`.

- You create a job once, then download daily CSV files.
- A new job backfills only the 30 days before it was created. Older impressions are not available.
- The first report takes 24 to 48 hours (the docs give both numbers).
- Files disappear after 60 days (30 for backfilled ones), so rows must be copied locally.
- Corrections arrive as a new report for the same period and must replace the old rows.
- The docs do not say whether CTR is 0-1 or 0-100. We store the raw value and treat the channel as
  using percentages if any value is above 1. **To check against real data.**
- The docs say these reports are "available for channels", with no eligibility condition. `auth`
  still checks `reportTypes.list` before creating the job. **To confirm on a real channel.**
- A job can expire if its reports are not downloaded "for a prolonged period of time".

## Analytics data lags 48 to 72 hours

It is also daily only, in Pacific time. A "72h after" window is therefore three whole Pacific
days. The default window is 7 days, so a verdict is possible about 10 days after a change.

## View counting changed on 2026-11-16

Co-views now count in `views` and `estimatedMinutesWatched`, but not in `engagedViews`.
Comparisons that cross that date are skewed, so diagnosis compares `engagedViews`. Known breaks are
listed in `config.py`. `measure_change` (phase 4) must return `inconclusive` if one falls inside
either window, or between the two.

## videos.update clears what you leave out

Updating `snippet` without `description` or `tags` erases them, and `title` and `categoryId`
are required. Omitting `defaultAudioLanguage` resets it to en-US. Writes must send the whole
current snippet back. Title updates are also blocked while a Title Test & Compare is running.

## Logins expire weekly in Testing mode

OAuth apps that are External and in "Testing" get refresh tokens that last 7 days. Google documents
this only for Testing, so "In production" should avoid it even without verification. The docs do not
say so outright, or say what happens to tokens issued earlier. **To confirm: a login made after
publishing still works on day 8.**

New projects can also choose a "Personal" user type with no 7-day limit and no warning screen. It
cannot be applied to an existing External project, and works only for the project creator's own
Google account. Untested here, including with Brand Account channels.

## Conflicting scope docs

The `reports.query` page says it now requires `youtube.readonly`, but its own scope table omits
that scope. We request `youtube.force-ssl` and `yt-analytics.readonly`. **To confirm on the
first real `auth` run**, which probes the API.

## MCP SDK 2.x

`FastMCP` is now called `MCPServer`.

## Shorts are not labelled

The Data API does not say whether a video is a Short. Videos are compared only with others on the
same side of 3 minutes, which puts short horizontal videos in the same group as Shorts.
