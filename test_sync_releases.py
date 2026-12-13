from sync_releases import is_current, pending, upstream_pending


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
    assert [(a["name"], tag) for _, a, tag in upstream_pending(source, releases)] == [("Voices-1.1.ipa", "Voices-v1.1")]
