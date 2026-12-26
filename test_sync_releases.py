import plistlib
import urllib.error
import zipfile
from pathlib import Path

import add_app
import sync_releases
from sync_releases import drop_gone, is_current, pending, sign, upstream_pending


def _rel(tag, when, *names):
    base = "https://git.serrebiradio.com/serrebi/App-iOS/releases/download"
    return {"published_at": when, "assets": [{"name": n, "browser_download_url": f"{base}/{tag}/{n}"} for n in names]}


def test_pending_skips_listed_and_non_ios_assets():
    listed = "https://git.serrebiradio.com/serrebi/App-iOS/releases/download/v1.0/App-1.0-iOS.ipa"
    source = {"apps": [{"bundleIdentifier": "a", "versions": [{"version": "1.0", "downloadURL": listed}]}]}
    releases = [
        _rel("v1.2", "2026-12-11T10:00:00-07:00", "App-1.2-iOS.ipa", "App-1.2-tvOS.ipa"),
        _rel("v1.0", "2026-12-01T10:00:00-07:00", "App-1.0-iOS.ipa"),
        _rel("v1.1", "2026-12-05T10:00:00-07:00", "App-1.1-iOS.ipa"),
    ]
    assert [a["name"] for _, a in pending(source, releases)] == ["App-1.1-iOS.ipa", "App-1.2-iOS.ipa"]


def test_is_current_compares_numeric_versions():
    source = {"apps": [{"bundleIdentifier": "a", "versions": [{"version": "0.1.9"}]}]}
    assert is_current(source, {"CFBundleIdentifier": "a", "CFBundleShortVersionString": "0.1.10"})
    assert is_current(source, {"CFBundleIdentifier": "a", "CFBundleShortVersionString": "0.1.9"})  # rebuild
    assert not is_current(source, {"CFBundleIdentifier": "a", "CFBundleShortVersionString": "0.1.8"})
    assert is_current(source, {"CFBundleIdentifier": "new.app", "CFBundleShortVersionString": "1.0"})


def test_upstream_pending_rehosts_only_new_ipa():
    gh = "https://github.com/q/Voices/releases/download"
    rehosted = "https://git.serrebiradio.com/serrebi/serrebiALT/releases/download/Voices-v1.0/Voices-1.0.ipa"
    source = {"apps": [{"versions": [{"downloadURL": rehosted}]}]}
    releases = [
        ("q/Voices", {"tag_name": "v1.1", "assets": [{"name": n, "browser_download_url": f"{gh}/v1.1/{n}"}
                                                     for n in ("Voices-1.1.ipa", "Voices-1.1-mac.zip")]}),
        ("q/Voices", {"tag_name": "v1.0", "assets": [{"name": "Voices-1.0.ipa"}]}),
    ]
    assert [(a["name"], tag, repo) for _, a, tag, repo in upstream_pending(source, releases)] == [
        ("Voices-1.1.ipa", "Voices-v1.1", "q/Voices")
    ]


def test_sign_declares_entitlements_in_app_and_extension(monkeypatch, tmp_path):
    ipa = tmp_path / "Demo.ipa"
    exes = ["Payload/Demo.app/Demo", "Payload/Demo.app/PlugIns/V.appex/V"]
    with zipfile.ZipFile(ipa, "w") as z:
        for exe in exes:
            folder, name = exe.rsplit("/", 1)
            z.writestr(f"{folder}/Info.plist", plistlib.dumps({"CFBundleIdentifier": "q", "CFBundleExecutable": name}))
            z.writestr(exe, b"bin ")
        z.writestr("Payload/Demo.app/data.txt", b"kept")

    def ldid(args, check):
        ents = Path(next(a for a in args if a.startswith("-S"))[2:]).read_bytes()
        Path(args[-1]).write_bytes(Path(args[-1]).read_bytes() + ents)

    monkeypatch.setattr(sync_releases.subprocess, "run", ldid)
    assert add_app.read_ipa(ipa)[1] == []
    sign(ipa, {"com.apple.security.application-groups": ["group.q"]})
    assert add_app.read_ipa(ipa)[1] == ["com.apple.security.application-groups"]
    with zipfile.ZipFile(ipa) as z:
        assert all(b"group.q" in z.read(exe) for exe in exes)
        assert z.read("Payload/Demo.app/data.txt") == b"kept"


def test_drop_gone_keeps_the_newest_version():
    source = {"apps": [{"versions": [{"downloadURL": u} for u in ("gone3", "ok2", "gone1")]}]}
    assert drop_gone(source, lambda u: u.startswith("gone")) == 1
    assert [v["downloadURL"] for v in source["apps"][0]["versions"]] == ["gone3", "ok2"]


def test_is_gone_only_on_404(monkeypatch):
    def fail(error):
        def urlopen(*a, **k):
            raise error
        monkeypatch.setattr(sync_releases.urllib.request, "urlopen", urlopen)
        return sync_releases.is_gone("https://x/a.ipa")

    assert fail(urllib.error.HTTPError("u", 404, "", {}, None))
    assert not fail(urllib.error.HTTPError("u", 502, "", {}, None))
    assert not fail(urllib.error.URLError("down"))


def test_github_failure_does_not_stop_our_own_apps(monkeypatch):
    def limited(*a):
        raise urllib.error.HTTPError("u", 403, "rate limit exceeded", {}, None)

    monkeypatch.setattr(sync_releases, "_request", limited)
    assert sync_releases.upstream_releases() == []
