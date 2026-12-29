#!/usr/bin/env python3
"""Refresh the README list of open-source projects with merged PRs.

The README only lists project names (no PR numbers, statuses or descriptions).
Only merged pull requests to external projects are included. AI Agent / MCP
projects are placed first, followed by AI/LLM infrastructure and developer
tools. Projects are de-duplicated.
"""
import json
import os
import re
import time
import urllib.request
from pathlib import Path

GRAPHQL_URL = "https://api.github.com/graphql"
START_MARK = "<!-- LATEST_PRS:START -->"
END_MARK = "<!-- LATEST_PRS:END -->"

AGENT_REPOS = {
    "crewAIInc/crewAI",
    "trpc-group/trpc-agent-go",
    "bytedance/deer-flow",
    "aaif-goose/goose",
    "theagentrouter/agent-router",
    "Mai-with-u/MaiBot",
    "icip-cas/PPTAgent",
    "charmbracelet/crush",
    "virgiliojr94/book-to-skill",
    "jeremylongshore/tons-of-skills-marketplace",
    "mark3labs/mcp-go",
    "modelcontextprotocol/rust-sdk",
    "executeautomation/mcp-playwright",
    "AstrBotDevs/AstrBot",
    "pydantic/pydantic-ai",
}

AI_REPOS = {
    "neuml/txtai",
    "huggingface/candle",
    "docling-project/docling",
    "qdrant/qdrant",
    "tbphp/gpt-load",
    "QuantumNous/new-api",
    "traceloop/openllmetry",
    "oumi-ai/oumi",
    "miurla/morphic",
    "mufeedvh/code2prompt",
    "router-for-me/CLIProxyAPI",
}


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
        state
        merged
        createdAt
        repository {
          nameWithOwner
          description
          repositoryTopics(first: 10) { nodes { topic { name } } }
        }
      }
    }
  }
}
"""


def classify(repo, description, topics):
    if repo in AGENT_REPOS:
        return 0
    text = f"{repo} {description or ''} {' '.join(topics)}".lower()
    if re.search(r"\bagent(?:s|ic)?\b|\bmcp\b|model context protocol", text):
        return 0
    if repo in AI_REPOS:
        return 1
    if re.search(r"\bllm\b|\bgenai\b|generative ai|machine learning|deep learning|vector|inference|fine-tuning|\bml\b", text):
        return 1
    return 2


def fetch_projects(login, token):
    data = graphql(token, QUERY, {
        "q": f"is:pr author:{login} sort:created-desc",
        "first": 100,
    })
    nodes = (data.get("search") or {}).get("nodes") or []
    by_repo = {}
    for node in nodes:
        if not node:
            continue
        if not node.get("merged"):
            continue
        repo_obj = node.get("repository") or {}
        repo = (repo_obj.get("nameWithOwner") or "").strip()
        if not repo or repo.lower().startswith(f"{login.lower()}/"):
            continue
        created = node.get("createdAt") or ""
        prev = by_repo.get(repo)
        if prev is None or created > prev["createdAt"]:
            topics = [
                ((t.get("topic") or {}).get("name") or "")
                for t in ((repo_obj.get("repositoryTopics") or {}).get("nodes") or [])
            ]
            by_repo[repo] = {
                "repo": repo,
                "createdAt": created,
                "description": repo_obj.get("description") or "",
                "topics": [t for t in topics if t],
            }
    projects = list(by_repo.values())
    for project in projects:
        project["category"] = classify(project["repo"], project["description"], project["topics"])
    projects.sort(key=lambda p: (p["category"], -int(p["createdAt"][:4] or 0), p["createdAt"], p["repo"]), reverse=False)
    # Sort newest first within each category while keeping category order 0,1,2.
    projects.sort(key=lambda p: p["createdAt"], reverse=True)
    projects.sort(key=lambda p: p["category"])
    return projects


def build_markdown(projects):
    groups = [
        (0, "AI Agents & MCP"),
        (1, "AI / LLM Infrastructure"),
        (2, "Developer Tools"),
    ]
    parts = []
    for category, title in groups:
        items = [p for p in projects if p["category"] == category]
        if not items:
            continue
        lines = [f"**{title}**", ""]
        for item in items:
            repo_label = item["repo"].replace("|", "\\|")
            lines.append(f"- [{repo_label}](https://github.com/{item['repo']})")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def main():
    login = os.environ.get("PROFILE_USER") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "Fourfire-lee"
    readme_path = Path(os.environ.get("README_PATH") or (Path(__file__).resolve().parents[2] / "README.md"))
    token = pick_token()

    projects = fetch_projects(login, token)
    if not projects:
        raise SystemExit("[prs] No merged PR projects returned; leaving README untouched.")

    body = build_markdown(projects)
    text = readme_path.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(START_MARK) + r".*?" + re.escape(END_MARK), re.S)
    if not pattern.search(text):
        raise SystemExit(f"[prs] Markers not found in {readme_path}")
    replacement = f"{START_MARK}\n{body}\n{END_MARK}"
    new_text = pattern.sub(lambda _: replacement, text, count=1)
    if new_text != text:
        readme_path.write_text(new_text, encoding="utf-8", newline="\n")
        print(f"[prs] Updated {readme_path.name} with {len(projects)} contributed projects")
    else:
        print(f"[prs] README already up to date ({len(projects)} contributed projects)")
    counts = {c: sum(1 for p in projects if p["category"] == c) for c in (0, 1, 2)}
    print(f"[prs] Categories: agents={counts[0]}, ai={counts[1]}, devtools={counts[2]}")


if __name__ == "__main__":
    main()