#!/usr/bin/env python3
"""Best-effort Camo cache purge so GitHub README refreshes faster.

Background (verified):
- raw.githubusercontent.com serves Cache-Control: max-age=300 (5 minutes).
- GitHub Camo proxy respects origin Cache-Control headers, so README images already refresh within ~5 minutes.
- This script additionally finds Camo URLs rendered on the public profile/repo HTML pages (Camo URL tail = hex of
  original image URL) and sends HTTP PURGE to clear them immediately. Non-fatal if skipped.
"""
import os
import re
import time
import html as html_lib
import urllib.request


def fetch_text(url, timeout=20):
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (profile-skyline-purge)"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return html_lib.unescape(r.read().decode("utf-8", "ignore"))
        except Exception as e:
            last = e
            time.sleep(1.2 * (i + 1))
    raise last


def purge_all(target_urls):
    target_set = set(target_urls)
    owner = os.environ.get("PROFILE_USER") or os.environ.get("GITHUB_REPOSITORY_OWNER", "Fourfire-lee")
    repo_full = os.environ.get("PROFILE_REPO_FULL") or os.environ.get("GITHUB_REPOSITORY") or f"{owner}/{owner}"
    pages = [f"https://github.com/{owner}", f"https://github.com/{repo_full}"]

    camo_map = {}  # camo_url -> decoded_original_url
    for p in pages:
        try:
            body = fetch_text(p)
        except Exception as e:
            print(f"[camo] Could not read page {p}: {e}")
            continue
        found = set(re.findall(r"https://camo\.githubusercontent\.com/[a-f0-9]{40,64}/[0-9a-fA-F]+", body))
        for cu in found:
            tail = cu.rsplit("/", 1)[1]
            try:
                decoded = bytes.fromhex(tail).decode("utf-8", "ignore")
            except Exception:
                continue
            if decoded in target_set or any(t in decoded for t in ("assets/skyline3d/skyline-",)):
                camo_map[cu] = decoded

    if not camo_map:
        print("[camo] No matching Camo URLs found on public pages (normal on first run or while page HTML is cached). "
              "Origin Cache-Control is max-age=300, so README updates within ~5 minutes automatically.")
        return

    for cu, orig in camo_map.items():
        try:
            preq = urllib.request.Request(cu, method="PURGE", headers={"User-Agent": "profile-skyline-purge"})
            with urllib.request.urlopen(preq, timeout=15) as pr:
                print(f"[camo] PURGE {pr.status} for {orig}")
        except Exception as e:
            print(f"[camo] PURGE skipped for one URL (non-fatal): {e}")


if __name__ == "__main__":
    owner = os.environ.get("PROFILE_USER") or os.environ.get("GITHUB_REPOSITORY_OWNER", "Fourfire-lee")
    repo_full = os.environ.get("PROFILE_REPO_FULL") or os.environ.get("GITHUB_REPOSITORY") or f"{owner}/{owner}"
    repo = repo_full.split("/")[-1]
    branch = os.environ.get("PROFILE_BRANCH", "main")
    base = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/assets/skyline3d"
    purge_all([f"{base}/skyline-{m}.{ext}" for m in ("light", "dark") for ext in ("png", "gif")])
