"""Publish new iOS releases from Forgejo into apps.json, then commit and push.

    FORGEJO_TOKEN=... python3 sync_releases.py

Checks the latest release of every repo owned by OWNER. Each `*-iOS.ipa` asset
whose URL is not in apps.json yet is downloaded and added with the release notes.
Third-party apps in UPSTREAMS (GitHub repos) are followed too: the newest release's
.ipa, prereleases included, is re-hosted in a release of this repo, never linked on GitHub.
Unsigned ones are ad-hoc signed with the entitlements listed there (needs `ldid` on PATH).
Versions whose .ipa is gone (Forgejo keeps the newest releases' files only) are dropped.
Run by serrebialt-sync.timer on serrebiradio (deploy/serrebialt-sync.*).
"""
import json
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import add_app

OWNER = "serrebi"
# GitHub repo: entitlements to sign its .ipa with when it ships unsigned. AltStore only grants
# an App Group that the hosted .ipa already declares.
UPSTREAMS = {
    "hozosch/Reloq-C": {"com.apple.security.application-groups": ["group.org.reloq.tts.apple"]},
}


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


def upstream_pending(source, releases):
    """(release, asset, re-host tag, repo) for (repo, newest GitHub release) pairs whose .ipa is not re-hosted yet."""
    known = {v["downloadURL"] for a in source["apps"] for v in a["versions"]}
    out = []
    for repo, rel in releases:
        tag = f"{repo.split('/')[1]}-{rel['tag_name']}"
        for asset in rel.get("assets", []):
            url = f"{add_app.FORGEJO}/{add_app.REPO}/releases/download/{tag}/{asset['name']}"
            if asset["name"].endswith(".ipa") and url not in known:
                out.append((rel, asset, tag, repo))
    return out


def upstream_releases():
    """Newest release (prereleases included) of each UPSTREAMS repo."""
    out = []
    for repo in UPSTREAMS:
        # No token: the Forgejo one must never go to GitHub; 12 calls an hour fit the anonymous limit.
        try:
            with _request(f"https://api.github.com/repos/{repo}/releases?per_page=1", None) as r:
                out += [(repo, rel) for rel in json.loads(r.read())]
        except OSError as e:
            # GitHub's rate limit must not hold back our own apps; the next run tries again.
            print(f"skip {repo}: {e}")
    return out


def sign(ipa, entitlements):
    """Ad-hoc sign the app and its extensions in place, so the .ipa declares entitlements."""
    with tempfile.TemporaryDirectory() as d:
        ents, binary, signed = Path(d) / "ents.plist", Path(d) / "binary", Path(d) / "signed.ipa"
        ents.write_bytes(plistlib.dumps(entitlements))
        with zipfile.ZipFile(ipa) as src, zipfile.ZipFile(signed, "w") as dst:
            exes = set(add_app.executables(src))
            for item in src.infolist():
                data = src.read(item)
                if item.filename in exes:
                    binary.write_bytes(data)
                    subprocess.run(["ldid", "-Cadhoc", f"-S{ents}", f"-I{Path(item.filename).name}", str(binary)], check=True)
                    data = binary.read_bytes()
                dst.writestr(item, data)
        shutil.move(signed, ipa)


def is_gone(url):
    """True only on a definite 404: any other trouble keeps the version."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30):
            return False
    except urllib.error.HTTPError as e:
        return e.code == 404
    except OSError:
        return False


def drop_gone(source, gone=is_gone):
    """Remove older versions AltStore can no longer download. The newest always stays."""
    dropped = 0
    for app in source["apps"]:
        kept = app["versions"][:1] + [v for v in app["versions"][1:] if not gone(v["downloadURL"])]
        dropped += len(app["versions"]) - len(kept)
        app["versions"] = kept
    return dropped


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
    jobs = [(rel, asset, None, None) for rel, asset in pending(source, latest_releases(token))]
    jobs += upstream_pending(source, upstream_releases())
    for rel, asset, tag, repo in jobs:
        url = asset["browser_download_url"]
        notes = re.sub(r"<!--.*?-->", "", rel.get("body") or "", flags=re.S).strip()
        with tempfile.TemporaryDirectory() as d:
            ipa = Path(d) / asset["name"]
            with _request(url, None if tag else token) as r, ipa.open("wb") as f:
                shutil.copyfileobj(r, f)
            info, entitlements = add_app.read_ipa(ipa)
            if not is_current(source, info):
                # shortcut: an older version published as a repo's latest release is re-downloaded
                # and skipped every run; add a seen-list if that ever happens for real.
                print(f"skip {url}: older than listed version")
                continue
            if tag:
                if UPSTREAMS[repo] and not entitlements:
                    sign(ipa, UPSTREAMS[repo])
                url = add_app.upload(ipa, tag, notes)
            app = add_app.add(source, ipa, url, notes, rel["published_at"][:10])
        added.append(f"{app['name']} {app['versions'][0]['version']}")
        print(f"added {added[-1]} from {url}")
    if dropped := drop_gone(source):
        added.append(f"drop {dropped} versions without a download")
    if not added:
        git("push", "-q")  # a commit whose push failed last time
        return
    add_app.SOURCE.write_text(json.dumps(source, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    git("add", "apps.json")
    git("commit", "-q", "-m", ", ".join(added))
    git("push", "-q")


if __name__ == "__main__":
    main()
