#!/usr/bin/env python3
"""Check engineering blogs for new posts. Stdlib only.

Usage: check_feeds.py [--sources sources.json] [--state state/seen.json]
                      [--out new_posts.md] [--test-mode]

- First time a source is seen, its current posts are recorded silently (no backlog flood).
- New posts after that are written to --out (markdown). Exit code is always 0 unless the
  script itself crashes; per-source failures are recorded and reported.
- --test-mode forgets the newest post of every source before comparing, so a run
  produces a sample alert to prove the pipeline works end to end.
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urljoin

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 eng-blog-watch/1.0"
MAX_NEW_PER_SOURCE = 10
MAX_SEEN_PER_SOURCE = 500
MAX_ITEMS_PER_SOURCE = 60  # only the newest N posts of a source are considered (big archive feeds)
FAIL_ALERT_THRESHOLD = 3  # alert once at this many consecutive failures, then weekly


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml,application/rss+xml;q=0.9,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_rss(text):
    """Return [(link, title)] newest-first as listed by the feed (RSS 2.0 or Atom)."""
    root = ET.fromstring(text)
    items = []
    for el in root.iter():
        if local(el.tag) not in ("item", "entry"):
            continue
        title, link = "", ""
        for child in el:
            name = local(child.tag)
            if name == "title":
                title = (child.text or "").strip()
            elif name == "link":
                href = child.attrib.get("href")
                if href and (child.attrib.get("rel", "alternate") == "alternate"):
                    link = href.strip()
                elif child.text and not link:
                    link = child.text.strip()
        if link:
            items.append((link, html.unescape(title) or link))
    return items


def parse_html(text, base_url, pattern):
    """Scrape links matching pattern. Order of first appearance is kept."""
    rx = re.compile(r'<a\b[^>]*?href="([^"#?]*)"[^>]*>(.*?)</a>', re.S | re.I)
    want = re.compile(pattern)
    seen, items = set(), []
    for href, inner in rx.findall(text):
        if not want.search(href):
            continue
        link = urljoin(base_url, href).rstrip("/")
        if link in seen or link.rstrip("/") == base_url.rstrip("/"):
            continue
        seen.add(link)
        label = html.unescape(re.sub(r"<[^>]+>", " ", inner))
        label = re.sub(r"\s+", " ", label).strip()
        items.append((link, label or link.rsplit("/", 1)[-1].replace("-", " ")))
    return items


def parse_sitemap(text, pattern):
    """Posts from a sitemap.xml: <loc> matching pattern, newest <lastmod> first."""
    root = ET.fromstring(text)
    want = re.compile(pattern)
    rows = []
    for url in root.iter():
        if local(url.tag) != "url":
            continue
        loc = lastmod = ""
        for c in url:
            if local(c.tag) == "loc":
                loc = (c.text or "").strip().rstrip("/")
            elif local(c.tag) == "lastmod":
                lastmod = (c.text or "").strip()
        if loc and want.search(loc):
            rows.append((lastmod, loc))
    rows.sort(reverse=True)
    return [(loc, loc.rsplit("/", 1)[-1].replace("-", " ")) for _, loc in rows]


def parse_regex(text, src):
    """Posts embedded as JSON in a page. item_regex needs named groups: slug, title, date."""
    rx = re.compile(src["item_regex"])
    rows = {}
    for m in rx.finditer(text):
        g = m.groupdict()
        rows[g["slug"]] = (g.get("date", ""), g.get("title", g["slug"]))
    ordered = sorted(rows.items(), key=lambda kv: kv[1][0], reverse=True)
    return [(src["url_template"].format(slug=slug), html.unescape(title)) for slug, (_, title) in ordered]


def debug_dump(name, text):
    hrefs = re.findall(r'href="([^"#]{4,160})"', text)
    locs = re.findall(r"<loc>([^<]+)</loc>", text)
    if locs:
        eng = [l for l in locs if "engineer" in l.lower()]
        print(f"[DEBUG] {name}: {len(locs)} locs, {len(eng)} with 'engineer': {eng[:15]}", file=sys.stderr)
    blog = [h for h in dict.fromkeys(hrefs) if "blog/engineering" in h]
    print(f"[DEBUG] {name}: blog hrefs ({len(blog)}): {blog[25:90]}", file=sys.stderr)
    print(f"[DEBUG] {name}: {len(text)} bytes; head={text[:200]!r}", file=sys.stderr)
    print(f"[DEBUG] {name}: {len(hrefs)} hrefs; sample={hrefs[:25]}", file=sys.stderr)


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def probe(urls):
    """Debug helper: report status/size/structure for candidate URLs."""
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read().decode("utf-8", errors="replace")
                ct = r.headers.get("Content-Type")
                status = r.status
        except Exception as e:
            print(f"[PROBE] {u} -> {type(e).__name__}: {e}")
            continue
        links = list(dict.fromkeys(re.findall(r"/(?:blog/)?engineering/[A-Za-z0-9_/-]{3,90}", body)))
        print(f"[PROBE] {u} -> {status} {ct} {len(body)}B head={body[:150]!r}")
        print(f"[PROBE]   engineering-ish paths ({len(links)}): {links[:40]}")
        for rx in os.environ.get("PROBE_GREP", "").split("||"):
            if not rx:
                continue
            ms = list(re.finditer(rx, body))
            print(f"[PROBE]   grep {rx!r}: {len(ms)} matches")
            for m in ms[:3]:
                print(f"[PROBE]     ...{body[max(0, m.start()-150):m.end()+200]!r}")
        print(f"[PROBE]   lastBuildDate/pubDate: {re.findall(r'<(?:lastBuildDate|pubDate)>([^<]+)<', body)[:2]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", nargs="*", help="debug: inspect these URLs and exit")
    ap.add_argument("--sources", default="sources.json")
    ap.add_argument("--state", default="state/seen.json")
    ap.add_argument("--out", default="new_posts.md")
    ap.add_argument("--test-mode", action="store_true")
    args = ap.parse_args()
    if args.probe is not None:
        probe(args.probe)
        return 0

    sources = load_json(args.sources, [])
    state = load_json(args.state, {})
    report, failing, total_new = [], [], 0
    ok_lines = []

    for src in sources:
        name = src["name"]
        entry = state.get(name, {"seen": [], "fails": 0})
        try:
            text = fetch(src["url"])
            if src["type"] == "rss":
                items = parse_rss(text)
            elif src["type"] == "regex":
                items = parse_regex(text, src)
            elif src["type"] == "sitemap":
                items = parse_sitemap(text, src["link_pattern"])
            else:
                items = parse_html(text, src["url"], src["link_pattern"])
            if not items:
                debug_dump(name, text)
                raise ValueError("fetched OK but found 0 posts (feed/page format changed?)")
            items = items[:MAX_ITEMS_PER_SOURCE]
        except Exception as e:  # per-source isolation
            entry["fails"] = entry.get("fails", 0) + 1
            entry["last_error"] = f"{type(e).__name__}: {e}"[:300]
            state[name] = entry
            print(f"[FAIL] {name}: {entry['last_error']}", file=sys.stderr)
            if entry["fails"] == FAIL_ALERT_THRESHOLD or (entry["fails"] > FAIL_ALERT_THRESHOLD and entry["fails"] % 7 == 0):
                failing.append((name, entry["fails"], entry["last_error"]))
            continue

        entry["fails"] = 0
        entry.pop("last_error", None)
        first_run = not entry.get("seen")
        seen = list(entry.get("seen", []))
        if args.test_mode and seen:
            seen = [s for s in seen if s != items[0][0]]
        seen_set = set(seen)
        new = [(l, t) for l, t in items if l not in seen_set]
        print(f"[OK] {name}: {len(items)} posts, {0 if first_run else len(new)} new")
        ok_lines.append(f"- ✅ {name}")

        if not first_run and new:
            total_new += len(new)
            report.append(f"### {name}")
            report += [f"- [{t}]({l})" for l, t in new[:MAX_NEW_PER_SOURCE]]
            if len(new) > MAX_NEW_PER_SOURCE:
                report.append(f"- …and {len(new) - MAX_NEW_PER_SOURCE} more")
            report.append("")

        merged = [l for l, _ in items] + [s for s in entry.get("seen", []) if s not in {l for l, _ in items}]
        entry["seen"] = merged[:MAX_SEEN_PER_SOURCE]
        state[name] = entry

    if failing:
        report.append("### Sources failing repeatedly")
        report += [f"- **{n}** — {c} runs in a row: `{err}`" for n, c, err in failing]
        report.append("")

    os.makedirs(os.path.dirname(args.state) or ".", exist_ok=True)
    with open(args.state, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)

    with open("heartbeat.md", "w") as f:
        f.write(f"Daily check ran fine. {len(ok_lines)}/{len(sources)} sources reachable, no new posts.\n\n")
        f.write("\n".join(ok_lines))
        for n, c, err in failing:
            f.write(f"\n- ❌ {n} ({c} runs failing)")
        f.write("\n")

    if report:
        with open(args.out, "w") as f:
            f.write("\n".join(report))
        print(f"{total_new} new post(s); report written to {args.out}")
    elif os.path.exists(args.out):
        os.remove(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
