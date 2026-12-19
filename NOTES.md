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
- The docs do not say whether CTR is 0-1 or 0-100. Real files use 0-1: one video had 4 impressions
  and a CTR of 0.25.
- The docs say these reports are "available for channels", with no eligibility condition. Confirmed
  on a small channel of only Shorts. The first files arrived within a day, in no particular order.
- A job can expire if its reports are not downloaded "for a prolonged period of time".

## Analytics data lags 48 to 72 hours

It is also daily only, in Pacific time. A "72h after" window is therefore three whole Pacific
days. The default window is 7 days, so a verdict is possible about 10 days after a change.

## View counting changed on 2026-11-16

Co-views now count in `views` and `estimatedMinutesWatched`, but not in `engagedViews`.
Comparisons that cross that date are skewed, so diagnosis compares `engagedViews`. Known breaks are
listed in `config.py`. `measure_change` returns `inconclusive` if one falls inside either window or
between the two.

## videos.update clears what you leave out

Updating `snippet` without `description` or `tags` erases them, and `title` and `categoryId`
are required. Writes must send the whole current snippet back. Omitting `defaultAudioLanguage` resets
it to en-US, so editing a video that never had one labels it as English. We send the text language
instead if there is one, and warn otherwise. Title updates are also blocked while a Title Test & Compare is running.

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
that scope. `youtube.force-ssl` plus `yt-analytics.readonly` works on a real channel.

## MCP SDK 2.x

`FastMCP` is now called `MCPServer`.

## Shorts are not labelled in the Data API

The Analytics dimension `creatorContentType` gives `shorts` or `videoOnDemand`. It works with a
filter on one video, but not together with the `video` dimension.

## Shorts need different rules

On the first real channel (all Shorts), 88% of views came from the Shorts feed, and videos got 96 to
99% of their views in the first 5 days. CTR says nothing there, and before/after tests of an edit
have almost no traffic left to measure. The first version of the diagnosis called a hit video broken,
because every Short loses viewers steadily and the biggest drop always looks like a problem. Drops
are now compared with other Shorts at the same moment.

## Thumbnails cannot be fully restored

There is no API for going back to an automatic thumbnail, or for downloading the original upload.
Rollback uploads the largest copy YouTube serves, as a custom thumbnail. `shortsAspectRatio` (the
vertical image) exists only for Shorts with a custom thumbnail. Image servers cache for 2 hours, so
right after a change the old picture may still be served. We remember our own uploads for that reason.

## A plain before/after comparison is badly wrong

One Short went from 1,461 views a day to 5 in four days without any edit. Any change made in between
would look like a disaster. The expected fall comes from other videos at the same age or, if fewer
than 3 have data, from the video's own trend. How much those videos disagree widens the result's range.
Impressions older than 30 days do not exist for a new user, so the own-trend fallback is common at first.

In simulations with no real effect, under 8% of measurements got a verdict. Uncertainty comes from
day-to-day variation, not only from the number of clicks, because days differ more than chance allows.
