# serrebiALT

AltStore source (apps.json) for serrebidev iOS apps. Served from https://altstore.serrebiradio.com/apps.json. That domain proxies the Forgejo raw file (deploy/nginx.conf, live at /etc/nginx/conf.d/altstore.serrebiradio.com.d/source.conf). Forgejo is the source of truth for code, .ipa releases and issues; GitHub, if it returns, is a push mirror only. Never point apps.json or app URLs back at GitHub.

- Add a version: `python add_app.py App.ipa --notes "..."` (uploads to a release here via the Forgejo API; needs FORGEJO_TOKEN, the tea login token works) or with `--url` for an already hosted .ipa. Then commit + push apps.json.
- Auto-publish: `sync_releases.py` runs every 5 min on serrebiradio (/opt/serrebiALT clone, deploy/serrebialt-sync.{service,timer}, token in /etc/serrebialt-sync.env). It adds the newest `*-iOS.ipa` of every serrebi repo's latest Forgejo release that apps.json lacks, then commits + pushes. Name iOS release assets `<App>-<version>-iOS.ipa`. Third-party apps: add the GitHub repo to `UPSTREAMS` (with the entitlements to ad-hoc sign it with if its .ipa ships unsigned; uses `ldid` from ProcursusTeam/ldid, at /usr/local/bin on the server); its newest release .ipa (prereleases too) is re-hosted in a serrebiALT release tagged `<repo>-<tag>`. First time, seed the app entry in apps.json by hand (developerName, description). Log: `journalctl -u serrebialt-sync`.
- Versions list is newest first; AltStore treats the first entry as latest. Re-adding an existing version replaces its entry (re-host after a rebuild).
- appPermissions must match the .ipa exactly or AltStore refuses install; add_app.py derives it.
- Forgejo keeps .ipa files of the newest releases only; the sync drops older versions from apps.json once their download is a 404.
- One bad value (empty iconURL, non-text privacy value) makes AltStore reject the whole source, not just that app. AltStore PAL always rejects it: no notarized apps, so no `marketplaceID`. Never add one, Classic then rejects the source.
- Test: `python -m pytest -q`.
- Spec: https://faq.altstore.io/developers/make-a-source

## Agent skills

### Issue tracker

Issues are tracked in this repo's Forgejo Issues at git.serrebiradio.com, via the `tea` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
