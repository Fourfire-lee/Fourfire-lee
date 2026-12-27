#!/usr/bin/env python3
"""Fetch GitHub contribution calendar (GraphQL) and optionally merge private default-branch commits (REST).

Privacy by design:
- Only integer per-day counts leave this script. Repository names, commit messages and SHAs are never stored in cells data.
- Private repo commits are only added when GraphQL is not already reporting restricted contributions (prevents double counting).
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
                # Still retry once for rate-limited 403, but fail fast on hard auth/perm errors after 2 tries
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


def fetch_data(login):
    token, token_src = pick_token()
    now_utc = datetime.now(timezone.utc)
    from_dt = (now_utc - timedelta(days=364)).replace(hour=0, minute=0, second=0, microsecond=0)
    from_iso = from_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    to_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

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
    gql = http_json(GRAPHQL_URL, token, method="POST", payload={
        "query": query,
        "variables": {"login": login, "from": from_iso, "to": to_iso},
    })
    if "errors" in gql:
        raise RuntimeError(f"GraphQL errors: {gql['errors']}")
    user = (gql.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user not found: {login}")

    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]
    restricted = cc.get("restrictedContributionsCount") or 0
    gh_weeks = cal["weeks"]
    weeks_count = len(gh_weeks)

    daily = {}
    weeks_out = []
    cells = []
    for w_idx, wk in enumerate(gh_weeks):
        days = wk["contributionDays"]
        weeks_out.append({"days": [{"date": d["date"]} for d in days]})
        for d in days:
            ds = d["date"]
            c = int(d["contributionCount"])
            daily[ds] = c
            dt = date.fromisoformat(ds)
            row = (dt.weekday() + 1) % 7  # 0=Sunday .. 6=Saturday (GitHub calendar rows)
            cells.append({"date": ds, "w": w_idx, "row": row, "count": c, "level": 0})

    public_total = sum(daily.values())
    private_added = 0
    priv_mode = os.environ.get("INCLUDE_PRIVATE_COMMITS", "auto").strip().lower()
    exclude_names = {x.strip() for x in os.environ.get("EXCLUDE_PRIVATE_REPOS", "").split(",") if x.strip()}

    if priv_mode in ("0", "false", "no", "off"):
        print("[fetch] INCLUDE_PRIVATE_COMMITS=0 -> public GraphQL calendar only.")
    elif restricted > 0:
        print(f"[fetch] GraphQL already includes restricted contributions ({restricted}); skip REST private commits to avoid double counting.")
    else:
        try:
            repos = rest_paged("/user/repos?affiliation=owner,collaborator&sort=pushed", token, max_pages=10)
            priv_repos = [r for r in repos if r.get("private") and r.get("default_branch") and r.get("full_name") not in exclude_names]
            print(f"[fetch] Token source={token_src}; found {len(priv_repos)} private repos accessible (after exclusions).")
            seen_sha = set()
            by_repo_summary = []
            for r in priv_repos:
                q = urllib.parse.urlencode({
                    "sha": r["default_branch"],
                    "author": login,
                    "since": from_iso,
                })
                commits = rest_paged(f"/repos/{r['full_name']}/commits?{q}", token, max_pages=40)
                cnt = 0
                for item in commits:
                    sha = item.get("sha")
                    if not sha or sha in seen_sha:
                        continue
                    seen_sha.add(sha)
                    dstr_iso = item["commit"]["author"]["date"]
                    ds = parse_iso_utc(dstr_iso).date().isoformat()
                    if ds not in daily:
                        continue  # outside displayed 365-day window
                    daily[ds] += 1
                    cnt += 1
                private_added += cnt
                by_repo_summary.append(cnt)
            print(f"[fetch] Added {private_added} unique private commits across {len(priv_repos)} private repos (repo names kept in memory only, not written to disk).")
        except Exception as e:
            print(f"[fetch] WARN: private REST merge unavailable ({e}); continuing with public GraphQL data only.")

    # Merge daily map back into cells
    for cell in cells:
        cell["count"] = daily[cell["date"]]

    # Rank-quartile levels among active days -> guarantees healthy color jitter across L1-L4
    active_pairs = sorted((c["count"], c["date"]) for c in cells if c["count"] > 0)
    n = len(active_pairs)
    level_by_date = {}
    for k, (_, ds) in enumerate(active_pairs):
        lvl = min(4, 1 + (4 * k) // max(1, n))
        level_by_date[ds] = lvl
    for cell in cells:
        cell["level"] = level_by_date.get(cell["date"], 0)

    active_counts = sorted(c for c in daily.values() if c > 0)
    peak = max(daily.values()) if daily else 0
    scale_peak = peak
    if n >= 8:
        # Use 92nd percentile of active days for bar-height normalization so a single outlier day doesn't flatten others
        p92 = active_counts[min(len(active_counts) - 1, int(len(active_counts) * 0.92))]
        scale_peak = max(4, p92)

    all_dates = sorted(daily.keys())
    stats = {
        "total": int(sum(daily.values())),
        "active": int(sum(1 for c in daily.values() if c > 0)),
        "peak": int(peak),
        "scalePeak": int(scale_peak),
        "weeks": int(weeks_count),
        "firstDate": all_dates[0],
        "lastDate": all_dates[-1],
        "publicTotal": int(public_total),
        "privateAdded": int(private_added),
    }
    print(f"[fetch] Summary: total={stats['total']} (public={public_total}, privateAdded={private_added}), "
          f"active={stats['active']}, peak={peak}, scalePeak={scale_peak}, weeks={weeks_count}, "
          f"range={all_dates[0]}..{all_dates[-1]}")
    return {"stats": stats, "cells": cells, "weeks": weeks_out}


if __name__ == "__main__":
    login = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PROFILE_USER", "Fourfire-lee")
    out_path = os.environ.get("CELLS_OUT", "cells.json")
    data = fetch_data(login)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print(f"[fetch] Wrote {out_path} (contains only dates and counts, no repo names)")
