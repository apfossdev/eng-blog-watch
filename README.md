# eng-blog-watch

Watches 11 engineering blogs and sends **one daily digest issue (= one email)** with up to
3 picks relevant to a DevOps / SRE / platform / infrastructure engineer.

## How it works
`.github/workflows/check.yml` (daily cron + manual run) → `check_feeds.py`:
1. fetch every source in `sources.json` (`rss`, `sitemap`, `html`, `regex` types)
2. diff against `state/seen.json` (first sighting of a source is seeded silently)
3. triage new posts: **AI** (repo secret `ANTHROPIC_API_KEY` → `claude-haiku-5-5`, or
   `GEMINI_API_KEY` → `gemini-3.1-flash-lite`; override with `TRIAGE_PROVIDER` / `TRIAGE_MODEL`) → falls back to **keyword scoring** on any failure
4. open the digest issue; picks (score >= 6, max 3) stay open, no-pick digests auto-close (email still sent)
5. commit `state/seen.json` and `archive/YYYY-MM.jsonl` (every new post with score/tags/reason)

The digest ends with a health line (sources OK / failing) and which triage method ran.

## Setup
- Repo secret `ANTHROPIC_API_KEY` or `GEMINI_API_KEY` (Settings → Secrets and variables → Actions). Without it the
  keyword fallback is used. Set a spend limit on the key.
- Manual run: Actions → "Check engineering blogs" → Run workflow. `test_mode` treats the newest
  post of every source as new (issue is titled `[TEST]`, nothing is archived).
- Debug a source: run with `probe_urls` (and optional `probe_grep` regexes).

## Tuning
Edit the regexes / `SOURCE_PRIOR` / `MAX_PICKS` / `PICK_THRESHOLD` at the top of `check_feeds.py`,
or the system prompt for AI triage. Add blogs in `sources.json`.
