# eng-blog-watch

Checks a list of engineering blogs every day at ~06:00 IST and opens a GitHub issue
(you get an email) when any of them publishes something new.

- `sources.json` — blogs to watch (`rss` feeds, or `html` scrape with a link regex)
- `check_feeds.py` — stdlib-only checker; remembers seen posts in `state/seen.json`
- `.github/workflows/check.yml` — daily cron + manual run

## Behaviour
- First run records current posts silently (no backlog flood).
- A source that fails 3 runs in a row is listed in the next issue.
- Manual run: Actions → "Check engineering blogs" → Run workflow. Tick `test_mode`
  to get a sample issue proving the alert path works.

## Adding or filtering sources
Edit `sources.json`. Later, a keyword filter for infra topics can go in `check_feeds.py`.
