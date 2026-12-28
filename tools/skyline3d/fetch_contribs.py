#!/usr/bin/env python3
"""Fetch GitHub contribution calendar (GraphQL) for a multi-year range and optionally merge private commits.

Privacy by design:
- Only integer per-day counts leave this script. Repository names, commit messages and SHAs are never stored in cells data.
- Private repo commits are only added when GraphQL is not already reporting restricted contributions (prevents double counting).
- Display window starts at SKYLINE_START_DATE (default 2025-06-01) so 2025 and 2026 both show up in the 3D skyline.
"""
import os
import sys
import json
import time
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, timezone, date

GRAPHQL_URL = "https://api.github.com/graphql"
REST_BASE = "https://api.github.com"


def pick_token():
    for k in ("PROFILE_3D_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        v = os.environ.get(k, "").strip()
        if v:
            return v, k
    raise SystemExit("No token found. Set PROFILE_3D_TOKEN or GITHUB_TOKEN.")


def http_json(url, token, method="GET", payload=None, retries=4):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "fourfire-3d-skyline-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            code = getattr(e, "code", None)
            if code in (401, 403, 404) and attempt == 0:
                if code in (401, 404):
                    raise
            time.sleep(1.5 * (attempt + 1))
    raise last_err


def rest_paged(path_with_query, token, max_pages=30):
    out = []
    sep = "&" if "?" in path_with_query else "?"
    for page in range(1, max_pages + 1):
        batch = http_json(f"{REST_BASE}{path_with_query}{sep}per_page=100&page={page}", token)
        if not isinstance(batch, list):
            raise RuntimeError(f"Expected list from {path_with_query}, got {type(batch)}")
        out.extend(batch)
        if len(batch) < 100:
            break
    return out


def parse_iso_utc(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def fetch_graphql_daily(login, token, start_date, end_date):
    """Query contributionsCollection year by year (API limit: 1 year per query)."""
    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks { contributionDays { date contributionCount } }
          }
        }
      }
    }
    """
    daily = {}
    restricted_total = 0
    total_reported = 0
    cur = start_date
    chunks = []
    while cur <= end_date:
        chunk_end = min(end_date, date(cur.year, 12, 31))
        chunks.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)

    for cs, ce in chunks:
        gql = http_json(GRAPHQL_URL, token, method="POST", payload={
            "query": query,
            "variables": {
                "login": login,
                "from": cs.strftime("%Y-%m-%dT00:00:00Z"),
                "to": ce.strftime("%Y-%m-%dT23:59:59Z"),
            },
        })
        if "errors" in gql:
            raise RuntimeError(f"GraphQL errors: {gql['errors']}")
        user = (gql.get("data") or {}).get("user")
        if not user:
            raise RuntimeError(f"GitHub user not found: {login}")
        cc = user["contributionsCollection"]
        cal = cc["contributionCalendar"]
        restricted_total += int(cc.get("restrictedContributionsCount") or 0)
        total_reported += int(cal.get("totalContributions") or 0)
        for wk in cal["weeks"]:
            for d in wk["contributionDays"]:
                daily[d["date"]] = int(d["contributionCount"])
    return daily, restricted_total, total_reported


def fetch_data(login):
    token, token_src = pick_token()
    now_utc = datetime.now(timezone.utc)
    end_date = now_utc.date()
    start_str = os.environ.get("SKYLINE_START_DATE", "2025-06-01").strip() or "2025-06-01"
    start_date = date.fromisoformat(start_str)

    # Align chart start to Sunday (GitHub contribution grid row 0 = Sunday)
    aligned_start = start_date - timedelta(days=(start_date.weekday() + 1) % 7)

    daily, restricted_total, total_reported = fetch_graphql_daily(login, token, aligned_start, end_date)

    public_total = sum(v for k, v in daily.items() if aligned_start.isoformat() <= k <= end_date.isoformat())
    private_added = 0
    priv_mode = os.environ.get("INCLUDE_PRIVATE_COMMITS", "auto").strip().lower()
    exclude_names = {x.strip() for x in os.environ.get("EXCLUDE_PRIVATE_REPOS", "").split(",") if x.strip()}

    if priv_mode in ("0", "false", "no", "off"):
        print("[fetch] INCLUDE_PRIVATE_COMMITS=0 -> public GraphQL calendar only.")
    elif restricted_total > 0:
        print(f"[fetch] GraphQL already includes restricted contributions ({restricted_total}); skip REST private commits to avoid double counting.")
    else:
        try:
            repos = rest_paged("/user/repos?affiliation=owner,collaborator&sort=pushed", token, max_pages=10)
            priv_repos = [r for r in repos if r.get("private") and r.get("default_branch") and r.get("full_name") not in exclude_names]
            print(f"[fetch] Token source={token_src}; found {len(priv_repos)} private repos accessible (after exclusions).")
            seen_sha = set()
            from_iso = aligned_start.strftime("%Y-%m-%dT00:00:00Z")
            to_iso = end_date.strftime("%Y-%m-%dT23:59:59Z")
            for r in priv_repos:
                q = urllib.parse.urlencode({
                    "sha": r["default_branch"],
                    "author": login,
                    "since": from_iso,
                    "until": to_iso,
                })
                commits = rest_paged(f"/repos/{r['full_name']}/commits?{q}", token, max_pages=40)
                for item in commits:
                    sha = item.get("sha")
                    if not sha or sha in seen_sha:
                        continue
                    seen_sha.add(sha)
                    ds = parse_iso_utc(item["commit"]["author"]["date"]).date().isoformat()
                    if aligned_start.isoformat() <= ds <= end_date.isoformat():
                        daily[ds] = daily.get(ds, 0) + 1
                        private_added += 1
            print(f"[fetch] Added {private_added} unique private commits across {len(priv_repos)} private repos (names not written to disk).")
        except Exception as e:
            print(f"[fetch] WARN: private REST merge unavailable ({e}); continuing with public GraphQL data only.")

    # Build contiguous Sunday-aligned weeks and cells for every date in range
    weeks_out = []
    cells = []
    w_idx = 0
    cur = aligned_start
    while cur <= end_date:
        wk_days = []
        for row in range(7):
            dt = cur + timedelta(days=row)
            if dt > end_date:
                break
            ds = dt.isoformat()
            c = int(daily.get(ds, 0))
            wk_days.append({"date": ds})
            cells.append({"date": ds, "w": w_idx, "row": row, "count": c, "level": 0})
        weeks_out.append({"days": wk_days})
        w_idx += 1
        cur += timedelta(days=7)

    # Rank-quartile levels among active days -> guarantees healthy colour jitter across L1-L4 in the 3D view
    active_pairs = sorted((c["count"], c["date"]) for c in cells if c["count"] > 0)
    n = len(active_pairs)
    level_by_date = {}
    for k, (_, ds) in enumerate(active_pairs):
        lvl = min(4, 1 + (4 * k) // max(1, n))
        level_by_date[ds] = lvl
    for cell in cells:
        cell["level"] = level_by_date.get(cell["date"], 0)

    active_counts = sorted(c["count"] for c in cells if c["count"] > 0)
    peak = max(active_counts) if active_counts else 0
    scale_peak = peak
    if n >= 8:
        p92 = active_counts[min(len(active_counts) - 1, int(len(active_counts) * 0.92))]
        scale_peak = max(4, p92)

    stats = {
        "total": int(sum(c["count"] for c in cells)),
        "active": int(n),
        "peak": int(peak),
        "scalePeak": int(scale_peak),
        "weeks": int(len(weeks_out)),
        "firstDate": cells[0]["date"] if cells else aligned_start.isoformat(),
        "lastDate": cells[-1]["date"] if cells else end_date.isoformat(),
        "publicTotal": int(public_total),
        "privateAdded": int(private_added),
    }
    print(f"[fetch] Summary: total={stats['total']} (public={public_total}, privateAdded={private_added}), "
          f"active={stats['active']}, peak={peak}, scalePeak={scale_peak}, weeks={stats['weeks']}, "
          f"range={stats['firstDate']}..{stats['lastDate']}")
    return {"stats": stats, "cells": cells, "weeks": weeks_out}


if __name__ == "__main__":
    login = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PROFILE_USER", "Fourfire-lee")
    out_path = os.environ.get("CELLS_OUT", "cells.json")
    data = fetch_data(login)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print(f"[fetch] Wrote {out_path} (contains only dates and counts, no repo names)")