#!/usr/bin/env python3
"""Refresh the README latest-PR table from GitHub public PR search.

Only minimal metadata is written: repository name, PR number and PR link.
No PR titles or descriptions are included.
"""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

GRAPHQL_URL = "https://api.github.com/graphql"
START_MARK = "<!-- LATEST_PRS:START -->"
END_MARK = "<!-- LATEST_PRS:END -->"


def pick_token():
    for key in ("PROFILE_3D_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    raise SystemExit("No token found. Set PROFILE_3D_TOKEN, GH_TOKEN or GITHUB_TOKEN.")


def graphql(token, query, variables, retries=3):
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "fourfire-profile-pr-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    data = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    last_error = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(GRAPHQL_URL, data=data, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if payload.get("errors"):
                raise RuntimeError(f"GraphQL errors: {payload['errors']}")
            return payload.get("data") or {}
        except Exception as exc:
            last_error = exc
            if attempt + 1 < retries:
                time.sleep(1.5 * (attempt + 1))
    raise last_error


QUERY = """
query($q: String!, $first: Int!) {
  search(query: $q, type: ISSUE, first: $first) {
    nodes {
      ... on PullRequest {
        number
        url
        state
        merged
        createdAt
        repository { nameWithOwner }
      }
    }
  }
}
"""


def fetch_latest_prs(login, token, limit):
    data = graphql(token, QUERY, {
        "q": f"is:pr author:{login} sort:created-desc",
        "first": min(max(limit * 2, 20), 100),
    })
    nodes = (data.get("search") or {}).get("nodes") or []
    prs = []
    for node in nodes:
        if not node:
            continue
        if not (node.get("merged") or (node.get("state") or "").upper() == "OPEN"):
            continue
        repo = ((node.get("repository") or {}).get("nameWithOwner") or "").strip()
        number = node.get("number")
        url = node.get("url") or ""
        if not repo or not number or not url:
            continue
        prs.append({
            "repo": repo,
            "number": int(number),
            "url": url,
            "createdAt": node.get("createdAt") or "",
        })
    prs.sort(key=lambda p: (p["createdAt"], p["repo"], p["number"]), reverse=True)
    return prs[:limit]


def build_table(prs):
    lines = [
        "| Project | PR |",
        "| --- | :---: |",
    ]
    for pr in prs:
        repo_label = pr["repo"].replace("|", "\\|")
        lines.append(f"| [{repo_label}]({pr['url']}) | [#{pr['number']}]({pr['url']}) |")
    return "\n".join(lines)


def main():
    login = os.environ.get("PROFILE_USER") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "Fourfire-lee"
    limit = int(os.environ.get("LATEST_PR_LIMIT", "12"))
    readme_path = Path(os.environ.get("README_PATH") or (Path(__file__).resolve().parents[2] / "README.md"))
    token = pick_token()

    prs = fetch_latest_prs(login, token, limit)
    if not prs:
        raise SystemExit("[prs] No open/merged PRs returned; leaving README untouched.")

    table = build_table(prs)
    text = readme_path.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(START_MARK) + r".*?" + re.escape(END_MARK), re.S)
    if not pattern.search(text):
        raise SystemExit(f"[prs] Markers not found in {readme_path}")
    replacement = f"{START_MARK}\n{table}\n{END_MARK}"
    new_text = pattern.sub(lambda _: replacement, text, count=1)
    if new_text != text:
        readme_path.write_text(new_text, encoding="utf-8", newline="\n")
        print(f"[prs] Updated {readme_path.name} with {len(prs)} latest PRs")
    else:
        print(f"[prs] README already up to date ({len(prs)} latest PRs)")
    top = prs[0]
    print(f"[prs] Newest: {top['repo']} #{top['number']}")


if __name__ == "__main__":
    main()
