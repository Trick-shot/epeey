# Handoff: Epeey (formerly Trickshot Invitations, repo invitation_system)

Last updated 2026-12-08. Written for whoever picks this up next (human or agent).

## 1) Goal

Run, test and deploy the multi-tenant QR invitation platform (Django 5 + DRF backend, React 19 + Vite frontend) for Erick (Trick-shot), then keep the test site current with `main`.

- Repo: https://github.com/Trick-shot/epeey (public; renamed from `invitation_system` in Dec 2026, and GitHub forwards the old address). `v2` was merged into `main` on 2026-11-11 with `--no-ff`; `v2` is kept, `main` is the deploy branch.
- Site: https://epeey.tz (moved from test.trickshot.tech on 2026-12-02). Nothing redirects from the old address: the server's `inspofit` site answers for test.trickshot.tech now, so `deploy/nginx-old-domain-redirect.conf` is unused.
- Real SMS via Beem Africa, real email via Brevo SMTP, scanner at the door as the single authority on admission.
- Working style requested: mentor style (explain why before fixing), show commands and reasons, ask before sudo/destructive actions, never put secrets in chat or git, never print `.env`, never touch the other server 38.242.218.198.

## 2) Current State

**Deployed:** check with `git -C /var/www/projects/epeey log -1 --oneline` on the server. Last recorded here: `01cc32e` (#6, the Epeey icons) on 2026-12-05; #7 (Google and Apple sign-in) and #8 (start again with MySQL) were merged after it.

**Is it up?** `curl -s -o /dev/null -w '%{http_code}\n' https://epeey.tz/api/me/` must print 401. The start page answers 200 even when the app is stopped (nginx serves the built files), and Sentry sees nothing then.

**Server:** Ubuntu 24.04 at `167.86.72.150`, SSH as `root` with `~/.ssh/id_rsa` (no `~/.ssh/config`; `gh` CLI is not installed locally).
- App dir `/var/www/projects/epeey`, owned by `www-data`, cloned over SSH (`git@github.com:Trick-shot/epeey.git`; root's ed25519 key is registered with GitHub).
- systemd: `epeey` (gunicorn, socket `/run/epeey/gunicorn.sock` via `RuntimeDirectory`), `epeey-q` (django-q2 worker, 1 s broker poll, 20 s stop timeout). Both stop and restart with MySQL (`PartOf=mysql.service`) and start again when MySQL starts (`WantedBy=mysql.service`, which `update.sh` applies with `systemctl reenable`). See the 8 Dec outage under Changes Made.
- nginx site `/etc/nginx/sites-available/epeey` (443 + 80 redirect), includes `deploy/nginx-performance.conf` (gzip, immutable hashed assets, no-cache index.html). Let's Encrypt cert valid to 2027-01-29.
- MySQL 8 (shared, `validate_password` MEDIUM), database and user `invitations` (kept their name when the app became Epeey: renaming means moving every table, and nothing outside the server sees it), root password file `/root/.invitations-db-pass`.
- Private Node 22 at `/opt/node22` (no system Node); `/etc/epeey-build.env` carries `NODE_PATH_PREFIX`. A leftover `/opt/node20` from a failed run can be removed.
- Shared box: also hosts trickshotTech (apex trickshot.tech), nyumbaHub, rental_system and neighbour_guard under `/var/www/projects`, plus redis. The nginx site `safeHouse` (neighbour_guard, daphne :8000) was unlinked from `sites-enabled` on 2026-11-11 to hand `test.trickshot.tech` to this app; its config and service still exist.
- The server clock is CET (UTC+1), so journal times are an hour ahead of UTC. Ubuntu's unattended-upgrades installs security updates by itself, MySQL included.

**Messaging:**
- SMS: Beem, `MESSAGING_PROVIDER=beem`, sender `EPEEY` since 2026-12-05 (`BEEM_SENDER_ID` in the server `.env`; before that `NYUMBAHUB`, another business's name on the same Beem account). A workspace with its own Beem keys sends under its own sender. Verified end to end: Beem delivery report DELIVERED to Erick's phone.
- Email: Brevo SMTP relay, sender `Epeey <hello@mail.epeey.tz>` since 2026-12-05 (`DEFAULT_FROM_EMAIL` in the server `.env`; the subdomain mail.epeey.tz is authenticated in Brevo, DKIM and DMARC records at the epeey.tz DNS host). Before that `hello@trickshot.tech`. Reply-To is the support email set in the app under Platform, Settings. Server IP in Brevo's authorised IPs. Designed HTML emails (invite, reset, code) verified. Sign-up fails with 503 when the server can't send email.
- Sentry: `SENTRY_DSN`, `VITE_SENTRY_DSN`, `SENTRY_ENVIRONMENT=test` are in the server `.env`; `update.sh` tags releases `epeey@<sha>` (`invitations@<sha>` before the rename).

**Scheduled job:** django-q schedule `purge-deleted-workspaces` → `apps.tenancy.deletion.purge_due`, daily about 08:37 UTC (created by `update.sh` via `manage.py purge_deleted_workspaces --schedule`).

**Accounts on the test site:**
- Platform owner / superuser `erickluoga1722@gmail.com` (password shown once at bootstrap, not stored anywhere by me).
- Superadmin `erickluoga@trickshot.tech` (password chosen by Erick; it passed through chat, so rotate it).
- Demo data from `SEED_DEMO=1`: workspace `nyoni` with `erick@nyoni.tz` (admin), `joseph@nyoni.tz` (door staff), `owner@trickshot.tech` (platform), all with the public password `demo-password-123`, three events and guests. Test leftovers inside it: guest "Erick (SMS test)" on the Communion event (several deliveries to +255 766 719 100), a stray pending guest on the draft Kimaro Wedding, and door-staff member `erickluoga1722+staff@gmail.com`. **All demo data must be removed before any real client** (deleting the `nyoni` workspace from the platform view cascades).
- Other workspaces created during testing: `onboard`, `smoke-test` (local only), `erickluoga1722`, `morekaz_06` (on the server).

**Local dev:** clone at `/Users/macbook/projects/epeey`, `.venv` on Python 3.14, `.env` with SQLite, `Q_SYNC=True`, `SITE_URL=http://localhost:5173` (so set-password links point at Vite). Dev servers: `python manage.py runserver 8000` and `cd frontend && npm run dev -- --host`.

**Checks that pass on main:** pytest (146 tests on 2026-12-08), `ruff check .`, `tsc -p tsconfig.app.json --noEmit`, GitHub Actions `CI` and `Deploy` green.

## 3) Active Files

Deploy and ops (all under `deploy/` unless noted):
- `bootstrap.sh`: one-shot server setup. The repo is public now, so `curl | bash` works (see `deploy/README.md`); or copy it up and run `REPO=git@github.com:Trick-shot/epeey.git bash /root/bootstrap.sh` with `DOMAIN`, `OWNER_EMAIL`, `SEED_DEMO`.
- `update.sh`: the routine deploy. Pulls main, pip/migrate/collectstatic, Vite build into `dist-next` then atomic swap (keeps `dist-prev` and 7 days of old hashed assets), refreshes systemd units, runs `purge_deleted_workspaces --schedule`, restarts both services. Because it replaces itself with `git reset --hard` on its first lines, pull before running it when `update.sh` itself changed.
- `gunicorn.service`, `qcluster.service`: unit templates (`/srv/epeey` is sed-replaced with the real path).
- `nginx.conf`: SSL site template; `nginx-performance.conf`: the include.
- `move-to-epeey.sh`: the one-time move of the live server from the old names (`invitation_system` folder, `invitations` services and nginx site) to `epeey`. It prints how to roll back and what to remove once the new setup has run for a few days.
- `README.md` (deploy notes), `.github/workflows/ci.yml`, `.github/workflows/deploy.yml` (auto-deploy skeleton, skips until `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY` secrets exist).

App code touched by me:
- `apps/messaging/providers.py`: Beem provider (numeric `recipient_id`, nested error message), `tests/test_messaging.py`.
- `apps/messaging/views.py`: delivery-report webhook (Beem actually offers only a polling endpoint; see Next Steps).
- `backend/settings.py`: SMTP settings from env, `Q_CLUSTER` poll, Beem sender default.
- `apps/invitations/migrations/0002_alter_invitation_capacity.py` (was missing).
- `.env.example`, `.gitignore` (`.cache/`).

Server-side files of note: `/var/www/projects/epeey/.env` (never print; timestamped `.bak-*` copies next to it), `/etc/nginx/sites-available/epeey` (+ `.bak-*`), `/etc/systemd/system/epeey*.service`, `/etc/epeey-build.env`, `/root/.invitations-db-pass`, `/root/bootstrap.sh`.

## 4) Changes Made

Chronological, all committed to `main` with explanatory messages unless marked "server only".

2026-11-11, merge and first deploy:
- Merged `v2` into `main` (`c254a4a`). Switched bootstrap, update script, deploy workflow and docs from `v2` to `main`; removed legacy `django.yml`/`node.js.yml` workflows (Python 3.7–3.9, root npm) and the unused root `package.json`/`package-lock.json`.
- Bootstrap fixes found on the real server: secrets generated with Python instead of `tr | head` (SIGPIPE under `pipefail`), DB password that satisfies MySQL `validate_password`, npm/pip caches inside the app dir (www-data's home is not writable), Node 22 instead of 20 (Vite 8/rolldown need 20.19+; npm silently drops the native binding otherwise), `git safe.directory` plus one git command per line so `set -e` catches failures, npm output no longer `--silent`, gunicorn socket under `RuntimeDirectory=invitations`.
- Added the missing migration `invitations.0002` (capacity validators).
- Read `EMAIL_HOST/PORT/USER/PASSWORD/USE_TLS/USE_SSL` from env (only backend and from-address were wired).
- Worker: 1 s broker poll (was 0.2 s, ~30% CPU idle), `TimeoutStopSec=20` (restarts took 90 s and ended in SIGKILL); `update.sh` refreshes unit files.
- Beem: `recipient_id` must be an integer (was `"d1"`); surface nested `data.message`/`error_code`; no default sender (`INFO` is retired on Beem). Five provider tests with `responses`.
- Server only: unlinked nginx `safeHouse`; handed `test.trickshot.tech` to this app; Brevo and Beem credentials entered by Erick in `.env`; `DEFAULT_FROM_EMAIL="Trickshot Invitations <hello@trickshot.tech>"`; Sentry keys; nginx performance include; `rerender_cards` run once (15 cards to JPEG).
- Server only: superadmin `erickluoga@trickshot.tech` created.

2026-11-12 onward: routine deploys of Erick's commits via `update.sh` (dee1b6b, 43ec1f2, ecee196, 50d5ff2, caf67a5, 21cf3bb, 4b05cf7, 4f52813, 696118e), each verified: migrations applied, both services active, journal clean, site 200.

Dec 2026, renamed to Epeey: the GitHub repo became `Trick-shot/epeey`; the deploy files moved to the folder `/var/www/projects/epeey`, the services `epeey` and `epeey-q`, the nginx site `epeey` (there was no old-domain site to carry over), the socket `/run/epeey/gunicorn.sock`, `/etc/epeey-build.env` and Sentry releases `epeey@<sha>`. The live server moves with `deploy/move-to-epeey.sh` (copy, fresh virtualenv, test the new socket, switch nginx, then the worker). The database and its user keep the name `invitations`. The first run (4 Dec) stopped at the fresh virtualenv, before anything switched: `sentry-sdk[django]>=2.74` had no upper bound, the new venv got Sentry 3.0, and 3.0 dropped `LoggingIntegration(sentry_logs_level=...)` in `backend/settings.py`. Fixed by capping it `<3` and pinning the new venv to the live site's versions. CI never saw it because it runs without `SENTRY_DSN`; `tests/test_settings.py` now loads the settings with Sentry on.

2026-12-05: `deploy/move-to-epeey.sh` ran on the server (first deploy on the new names: `8fff623`); its backup folder in `/root` keeps the old units and nginx files. The same day: sign-up with an emailed 6-digit code (#4), the SMS sender guests really get shown in the preview and Settings (#5), the Epeey icons and link previews (#6), and the server `.env` switched to sender `EPEEY` and `Epeey <hello@mail.epeey.tz>`.

2026-12-08, outage: at 06:43 server time (05:43 UTC) unattended-upgrades upgraded MySQL, which stops MySQL and then starts it again. `PartOf=mysql.service` (added 2 Dec so the worker restarts with MySQL, Sentry INVITATIONS-BACKEND-4 and -5) stopped `epeey` and `epeey-q` with it, and nothing started them again: PartOf passes on stops and restarts, never starts. For hours the start page loaded while every `/api` call answered 502, and Sentry saw nothing. The other apps on the server came back by themselves. Fixed in #8: both units are also `WantedBy=mysql.service`, and `update.sh` runs `systemctl reenable` so the server picks that up. A cron line at the same minute (trickshotTech's daily `settle_payments`) was a coincidence.

## 5) Failed Attempts

Each failure was diagnosed, explained and fixed; listed so nobody repeats them.
- `curl raw.githubusercontent.com/... | bash` returned 404: the repo is private; GitHub hides private repos as 404. Fix: scp the script, clone over SSH.
- Bootstrap exit 141 at the MySQL step: `tr </dev/urandom | head` killed by SIGPIPE under `set -o pipefail`.
- MySQL `ERROR 1819` password policy: hex-only password rejected by `validate_password` MEDIUM.
- npm exit 243 (`EACCES /var/www/.npm`): www-data's home is root-owned; npm's "root-owned files" hint was misleading.
- Vite build: `Cannot find module '@rolldown/binding-linux-x64-gnu'` on Node 20.18; npm skipped the optional dep because of its engines field. Also `npm run build --silent` hid the error.
- "dubious ownership" from git as root was swallowed by an `a && b && c` chain, so the server silently kept old code.
- gunicorn restart loop `[Errno 13]` binding `/run/invitations.sock`.
- Beem "Missing or invalid reference ID." (string `recipient_id`), then "Invalid Sender ID." (`INFO` retired), then with sender set the SMS was DELIVERED.
- Brevo `525 5.7.1 Unauthorized IP address`: server IP had to be added to Brevo's authorised IPs. Mail then queued but did not arrive until the sender/domain were verified in Brevo.
- Forgot-password for the platform owner sends nothing (no workspace membership); used the `+staff` alias for tests instead.
- Diagnostic `manage.py shell` that sourced `.env` with `set -a` hung; `decouple` reads `.env` itself, so don't source it.
- `pkill -f "manage.py shell -c"` matched its own `bash -c` and cut the SSH session.
- `grep -r` in `/etc/nginx/sites-enabled` found nothing: it doesn't follow symlinks; use `grep -R`.
- Local ports 8000/5173 were held by stale dev servers from other projects (neighbour_guard, zukin_events); killed with Erick's OK.

## 6) Next Steps

Routine deploy (the only command normally needed):
```
ssh root@167.86.72.150 'cd /var/www/projects/epeey && git fetch -q origin main && git reset -q --hard origin/main && sudo bash deploy/update.sh'
```
Then check `systemctl is-active epeey epeey-q`, `journalctl -u epeey -n 40 --no-pager`, and that `https://epeey.tz/api/me/` answers 401 (see "Is it up?" above).

Open items, in rough priority:
1. Remove all demo data (`nyoni` workspace, demo users, test guests, `+staff` member) before any real client, and redeploy without `SEED_DEMO`.
2. Owner password reset: `ForgotPasswordView` needs an owner-level reset token; today the platform owner has no self-service reset.
3. Delivery status: Beem has no webhook, only `GET https://dlrapi.beem.africa/public/v1/delivery-reports?dest_addr=&request_id=`. Add a django-q scheduled poll for `sent` deliveries older than ~5 min so the Send tab shows "Delivered". The existing webhook view can stay.
4. Rotate the superadmin password (it passed through chat).
5. An uptime check on `https://epeey.tz/api/me/` (expect 401), so an outage like 8 Dec's is noticed in minutes rather than hours.
6. Optional GitHub auto-deploy: create a dedicated deploy key for a sudo-capable user, add `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY` repo secrets; `deploy.yml` then runs `update.sh` on every push to main.
7. Small cleanups: `cp -n` → `cp --update=none` in `update.sh` (deprecation warnings), drop `expires 1y` from `nginx-performance.conf` (duplicate Cache-Control header), remove `/opt/node20`, remove the stray pending test guest on the draft Kimaro Wedding, decide the fate of the unlinked `safeHouse` nginx site and its daphne service, delete the unused `deploy/nginx-old-domain-redirect.conf`.
8. Keep an eye on the Sentry project for the `test` environment now that the DSNs are live.
