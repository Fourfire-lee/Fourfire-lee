#!/usr/bin/env python3
"""Single entrypoint used by GitHub Actions (and local runs): fetch -> render -> optional Camo purge."""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from fetch_contribs import fetch_data
from render import render_all
from purge_camo import purge_all


def main():
    login = os.environ.get("PROFILE_USER") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "Fourfire-lee"
    repo_full = os.environ.get("PROFILE_REPO_FULL") or os.environ.get("GITHUB_REPOSITORY") or f"{login}/{login}"
    branch = os.environ.get("PROFILE_BRANCH", "main")
    style = os.environ.get("SKYLINE_STYLE", "tokyo")
    out_dir = os.environ.get("SKYLINE_OUT_DIR") or str(HERE.parent.parent / "assets" / "skyline3d")
    do_purge = os.environ.get("SKYLINE_PURGE_CAMO", "0") == "1"

    data = fetch_data(login)
    render_all(data, out_dir, style=style, gif_frames=48)

    if do_purge:
        repo_name = repo_full.split("/")[-1]
        base = f"https://raw.githubusercontent.com/{login}/{repo_name}/{branch}/assets/skyline3d"
        urls = [f"{base}/skyline-{m}.{ext}" for m in ("light", "dark") for ext in ("png", "gif")]
        purge_all(urls)


if __name__ == "__main__":
    main()
