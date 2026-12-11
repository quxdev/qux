# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/). Versions before 0.8.3 predate this
file — their history is in `git log` and in [MIGRATION.md](MIGRATION.md), and is not
reconstructed here.

## [Unreleased]

## 0.9.0 - 2026-12-11

Security release. **Upgrading needs `manage.py migrate`, and a `QUX_TRUSTED_PROXY_COUNT` behind a reverse proxy** — see [MIGRATION.md](MIGRATION.md) §10.

### Security
- **token**: `<pk>/edit/` and `<pk>/delete/` looked tokens up without scoping them to the requesting user, so any signed-in user could rename or delete another user's API key by id. Both views now resolve only the caller's own tokens; another user's id returns 404 (#11).
- **auth**: `QuxSetPasswordView.post` skipped the check its `get` made and did not ask for the old password, so any signed-in session could overwrite an existing password. It now sends users who already have one to `change_password`, treats an empty or unusable password as none, and keeps the session alive after a legitimate set (#12).
- **auth**: magic link links are single-use and tied to the browser that requested them. In that browser, opening the link signs in with one click; in any other client (a mail scanner, another device, a link someone else sent) it shows a confirm page naming the account and signs in only on the button press (#13).
- **auth**: the invalid/expired link page no longer builds HTML from the `next` query value (reflected XSS) and no longer looks up and shows the account's email for a guessed user id (#13).
- **auth**: `next` is checked against the request host on password sign-in, magic link sign-in, complete-profile and set-password, so an off-site `next` falls back to `LOGIN_REDIRECT_URL` (#13).
- **auth**: the magic-link rate limit no longer trusts a client-supplied `X-Forwarded-For` or `User-Agent`; it keys on the client address, and reads `X-Forwarded-For` only as far as `QUX_TRUSTED_PROXY_COUNT` says (#13).
- **auth**: requesting a link for an address with no account no longer creates a `User`. The account is created when the emailed link is confirmed, so `post_save` receivers only see verified addresses (#13).
- **auth**: email lookups are case-insensitive, so `Alice@x.com` and `alice@x.com` no longer become two accounts. An address with two accounts, or whose username belongs to another account, is refused instead of signing in to a guessed account (#13).

### Added
- **auth**: `MagicLinkRequest` (migration `qux_auth.0007_magiclinkrequest`) logs each requested link: the address, `requested_from_ip` and `requested_from_user_agent`, and once confirmed, `consumed_at`, `consumed_from_ip` and the user. `consumed_at IS NULL` finds requests nobody followed through on. These are personal data.
- **auth**: `manage.py purge_magic_link_requests --days N` deletes old log rows; it refuses a period shorter than `PASSWORD_RESET_TIMEOUT`.
- **auth**: `login/link/new/<token>/` confirms a link sent to an address with no account. Existing links keep working.
- **settings**: `QUX_TRUSTED_PROXY_COUNT` (default `0`): the number of reverse proxies in front of the app.

### Changed
- **auth**: `message.html` no longer marks messages safe. A project that passes HTML through the `messages` context must build it with `format_html` or `mark_safe`.
- **auth**: the account-activation page shows a "Continue to your account" button instead of an inline link.
- **auth**: with `QUX_TRUSTED_PROXY_COUNT` left at `0` behind a proxy, every visitor shares one `MAGIC_LINK_RATE_LIMIT` bucket.

## 0.8.3 - 2026-08-24

### Fixed
- **_assets**: stable static paths (`qux/js/bootstrap/`, `qux/css/fonts/bootstrap-icons*.css`) were tracked as git symlinks into the gitignored, install-time bundle tree. In a clean checkout those links dangle, so setuptools dropped them from the wheel without a word: every downstream project 404'd on `bootstrap.bundle.min.js` and on every `bi bi-*` glyph. The paths are now declared by `manifest.ALIASES` and materialized at unpack time by `install.install_aliases()`. Downstream projects need no template or settings change — bump the pin and redeploy.
- **_assets**: a bundle marker outliving its files made every boot log `skip <bundle> (marker present)` while the files were absent. `install_bundle` now verifies a sentinel member from the zip and re-unpacks with a warning when the marker lies.
- **drf/log**: ship `qux_api_log/css/qux_api_log.css`. The admin change-list template referenced it but qux never contained it, so the Chart.js canvas (`maintainAspectRatio: false`) laid out zero pixels tall.

### Added
- **checks**: `qux.W001` system check names every declared asset the install lacks — missing bundle zip, un-unpacked bundle, absent alias source, missing or stale mirror — on every `manage.py check`, `collectstatic`, and `runserver`.
- **templatetags**: `{% qux_static %}` takes `optional=True`, rendering nothing when the file is absent. Used for the theme hooks qux references but does not ship (`css/forms.css`, `css/listview.css`, the cover assets), which 404'd hard under `ManifestStaticFilesStorage`.
- **tests**: `qux.tests.test_static_references` gates the whole class of defect — every template and CSS reference must resolve against what a *fresh install* holds, every `ALIASES` entry must match a bundle member, no static asset may be tracked as a symlink, and every generated path must be both gitignored and excluded from package data.

### Changed
- **_assets**: bumping a vendored library is now a four-step change — the new third step updates any `ALIASES` entry naming the old version, enforced by the reference tests.
- **static**: `qux/css/qux.css` imports `bootstrap/bootstrap.min.css` (the stable path) instead of `../../bootstrap/5.2.3/…`. No bundle version literal remains outside `manifest.py`.
