"""Publish new iOS releases from Forgejo into apps.json, then commit and push.

    FORGEJO_TOKEN=... python3 sync_releases.py

Checks the latest release of every repo owned by OWNER. Each `*-iOS.ipa` asset
whose URL is not in apps.json yet is downloaded and added with the release notes.
Run by serrebialt-sync.timer on serrebiradio (deploy/serrebialt-sync.*).
"""
import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import add_app

OWNER = "serrebi"


def _request(url, token):
    headers = {"Authorization": f"token {token}"} if token else {}
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120)


def _get(path, token):
    try:
        with _request(f"{add_app.FORGEJO}/api/v1{path}", token) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def _vkey(version):
    return tuple(int(p) if p.isdigit() else 0 for p in version.split("."))


def pending(source, releases):
    """(release, asset) pairs whose iOS .ipa is not in source yet, oldest first."""
    known = {v["downloadURL"] for a in source["apps"] for v in a["versions"]}
    out = [
        (rel, asset)
        for rel in releases
        for asset in rel.get("assets", [])
        if asset["name"].endswith("-iOS.ipa") and asset["browser_download_url"] not in known
    ]
    return sorted(out, key=lambda p: p[0]["published_at"])


def is_current(source, info):
    """True if info's version is at least the app's latest listed version (same = rebuild, replaced)."""
    app = next((a for a in source["apps"] if a["bundleIdentifier"] == info["CFBundleIdentifier"]), None)
    if app is None or not app["versions"]:
        return True
    return _vkey(info["CFBundleShortVersionString"]) >= _vkey(app["versions"][0]["version"])


def latest_releases(token):
    releases, page = [], 1
    while repos := _get(f"/users/{OWNER}/repos?limit=50&page={page}", token):
        for repo in repos:
            rel = _get(f"/repos/{repo['full_name']}/releases/latest", token)
            if rel:
                releases.append(rel)
        page += 1
    return releases


def main():
    token = os.environ.get("FORGEJO_TOKEN", "")
    here = Path(add_app.__file__).resolve().parent

    def git(*args):
        subprocess.run(["git", "-C", str(here), *args], check=True)

    git("pull", "-q", "--rebase")
    source = json.loads(add_app.SOURCE.read_text(encoding="utf-8"))
    added = []
    for rel, asset in pending(source, latest_releases(token)):
        url = asset["browser_download_url"]
        with tempfile.TemporaryDirectory() as d:
            ipa = Path(d) / asset["name"]
            with _request(url, token) as r, ipa.open("wb") as f:
                shutil.copyfileobj(r, f)
            info, _ = add_app.read_ipa(ipa)
            if not is_current(source, info):
                # shortcut: an older version published as a repo's latest release is re-downloaded
                # and skipped every run; add a seen-list if that ever happens for real.
                print(f"skip {url}: older than listed version")
                continue
            app = add_app.add(source, ipa, url, (rel.get("body") or "").strip(), rel["published_at"][:10])
        added.append(f"{app['name']} {app['versions'][0]['version']}")
        print(f"added {added[-1]} from {url}")
    if not added:
        return
    add_app.SOURCE.write_text(json.dumps(source, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    git("add", "apps.json")
    git("commit", "-q", "-m", ", ".join(added))
    git("push", "-q")


if __name__ == "__main__":
    main()
