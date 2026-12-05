#!/usr/bin/env bash
# One-time move of the live server to the epeey names (Dec 2026). Run once, as root, after the
# rename is on main:
#
#   cd /var/www/projects/invitation_system && git fetch -q origin main && git reset -q --hard origin/main
#   bash deploy/move-to-epeey.sh
#
# Old -> new:
#   folder     /var/www/projects/invitation_system          -> /var/www/projects/epeey
#   services   invitations, invitations-q                   -> epeey, epeey-q
#   socket     /run/invitations/gunicorn.sock               -> /run/epeey/gunicorn.sock
#   nginx      sites invitations, invitations-old-domain    -> epeey, epeey-old-domain
#   build env  /etc/invitations-build.env                   -> /etc/epeey-build.env
#   git        origin .../invitation_system.git             -> .../epeey.git
# Kept as they are: the database and its user (`invitations`), .env and its secrets, the
# certificates, the domains.
#
# Why it copies instead of moving: the site keeps running from the old folder while the new one is
# prepared and tested on its own socket; then nginx switches with a reload, which lets requests in
# flight finish. Why a fresh virtualenv: a venv writes its own absolute path into every script in
# .venv/bin, so a moved venv still points at the old folder and gunicorn would not start.
#
# Nothing old is deleted. The old folder, units and nginx files stay, switched off, so going back
# takes a few commands (printed at the end). Remove them once the new setup has run for a few days.
# Every check that fails stops the script before the step that would break something.
set -euo pipefail

OLD=/var/www/projects/invitation_system
NEW=/var/www/projects/epeey
DOMAIN="${DOMAIN:-epeey.tz}"
OLD_DOMAIN="${OLD_DOMAIN:-test.trickshot.tech}"
APP_USER=www-data
BACKUP="/root/epeey-move-$(date +%Y%m%d-%H%M%S)"
AVAIL=/etc/nginx/sites-available
ENABLED=/etc/nginx/sites-enabled

say() { printf '\n\033[1;35m== %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mStopped: %s\033[0m\n' "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "run as root"

if systemctl is-active --quiet epeey && ! systemctl is-active --quiet invitations; then
  echo "Already moved: epeey is running and invitations is not. Nothing to do."
  echo "(If an earlier run stopped at its last step, run: bash $NEW/deploy/update.sh)"
  exit 0
fi

say "Checks"
[ -d "$OLD/.git" ] || die "$OLD is not the app folder"
grep -q '/var/www/projects/epeey' "$OLD/deploy/update.sh" \
  || die "$OLD does not have the rename yet. Run the git fetch and reset at the top of this file first."
systemctl cat invitations >/dev/null 2>&1 || die "there is no invitations service to move from"
[ -f "$AVAIL/invitations" ] || die "there is no $AVAIL/invitations to copy"
if [ -e "$NEW" ] && [ ! -d "$NEW/.git" ]; then
  die "$NEW exists and is not an earlier, unfinished run of this script. Look at it before going on."
fi
command -v rsync >/dev/null || apt-get install -y -q rsync
need_kb=$(du -sk --exclude=.venv --exclude=node_modules "$OLD" | cut -f1)
free_kb=$(df -Pk "$(dirname "$NEW")" | awk 'NR==2 {print $4}')
# The copy, plus about 1 GB for the new virtualenv and node_modules.
[ "$free_kb" -gt $(( need_kb + 1048576 )) ] \
  || die "not enough disk: the copy needs about $(( (need_kb + 1048576) / 1024 )) MB, $(( free_kb / 1024 )) MB free"
echo "Copy: about $(( need_kb / 1024 )) MB. Free: $(( free_kb / 1024 )) MB."

say "Backups in $BACKUP"
mkdir -p "$BACKUP"
chmod 700 "$BACKUP"
cp -p /etc/systemd/system/invitations.service /etc/systemd/system/invitations-q.service "$BACKUP"/
cp -p "$AVAIL"/invitations* "$BACKUP"/
if [ -f /etc/invitations-build.env ]; then cp -p /etc/invitations-build.env "$BACKUP"/; fi
cp -p "$OLD/.env" "$BACKUP/dot-env"
echo "Units, nginx sites, the build env and .env copied (not printed)."

say "Git remote: the repo is Trick-shot/epeey now"
url="$(git -C "$OLD" remote get-url origin)"
git -C "$OLD" remote set-url origin "${url/invitation_system/epeey}"
echo "origin renamed (GitHub forwarded the old name until now)."

say "Copy $OLD to $NEW (the site keeps running from the old folder)"
rsync -a --update --exclude=/.venv/ --exclude=/frontend/node_modules/ "$OLD/" "$NEW/"
# bootstrap.sh wrote the folder into .env (MEDIA_ROOT). Point it at the new one; nothing is printed.
sed -i "s#${OLD}#${NEW}#g" "$NEW/.env"
chown "$APP_USER:$APP_USER" "$NEW/.env"
chmod 600 "$NEW/.env"
if grep -q "$OLD" "$NEW/.env"; then die "$NEW/.env still names the old folder"; fi
git config --system --get-all safe.directory 2>/dev/null | grep -qx "$NEW" || git config --system --add safe.directory "$NEW"

say "Fresh virtualenv in $NEW, with the package versions the live site runs"
# The move changes names, not versions: pin every package to what the old venv has. A plain install
# takes the newest of everything; on 4 Dec 2026 that pulled in Sentry 3.0, which broke settings.py.
PINS="$NEW/.cache/live-site-versions.txt"
mkdir -p "$NEW/.cache"
"$OLD/.venv/bin/pip" freeze --exclude-editable | grep '==' > "$PINS" || die "could not read the package versions in $OLD/.venv"
chown -R "$APP_USER:$APP_USER" "$NEW/.cache"
sudo -u "$APP_USER" -H bash -c "cd '$NEW' && { [ -x .venv/bin/python ] || python3 -m venv .venv; } && PIP_CACHE_DIR='$NEW/.cache/pip' .venv/bin/pip install -q -r requirements.txt -c '$PINS'"
sudo -u "$APP_USER" -H bash -c "cd '$NEW' && .venv/bin/python manage.py check && .venv/bin/python manage.py migrate --noinput && .venv/bin/python manage.py collectstatic --noinput >/dev/null"

if [ ! -f /etc/epeey-build.env ] && [ -f /etc/invitations-build.env ]; then
  cp -p /etc/invitations-build.env /etc/epeey-build.env
fi

say "Start the new web service next to the old one"
sed "s#/srv/epeey#${NEW}#g" "$NEW/deploy/gunicorn.service" > /etc/systemd/system/epeey.service
sed "s#/srv/epeey#${NEW}#g" "$NEW/deploy/qcluster.service" > /etc/systemd/system/epeey-q.service
systemctl daemon-reload
systemctl enable --now epeey
for _ in $(seq 1 30); do [ -S /run/epeey/gunicorn.sock ] && break; sleep 0.5; done
# /api/me/ without a login is answered by Django itself with 401: proof that the app starts, reads
# .env and routes, without logging anyone in. (It has no rate limit, unlike the login endpoint.)
code="$(curl -s -o /dev/null -w '%{http_code}' --unix-socket /run/epeey/gunicorn.sock \
  -H "Host: $DOMAIN" -H 'X-Forwarded-Proto: https' http://localhost/api/me/ || true)"
if [ "$code" != 401 ]; then
  journalctl -u epeey -n 30 --no-pager || true
  systemctl disable --now epeey || true
  die "the new web service answered '$code' instead of 401. Nothing was switched: the site still runs from $OLD."
fi
echo "The new web service answers on /run/epeey/gunicorn.sock."

say "Point nginx at the new folder and socket"
sed -e "s#${OLD}#${NEW}#g" -e "s#/run/invitations/#/run/epeey/#g" "$AVAIL/invitations" > "$AVAIL/epeey"
has_old_domain=0
if [ -f "$AVAIL/invitations-old-domain" ]; then
  cp -p "$AVAIL/invitations-old-domain" "$AVAIL/epeey-old-domain"
  has_old_domain=1
fi
links_to_new() {
  ln -sfn "$AVAIL/epeey" "$ENABLED/epeey"
  rm -f "$ENABLED/invitations"
  if [ "$has_old_domain" = 1 ]; then
    ln -sfn "$AVAIL/epeey-old-domain" "$ENABLED/epeey-old-domain"
    rm -f "$ENABLED/invitations-old-domain"
  fi
}
links_to_old() {
  ln -sfn "$AVAIL/invitations" "$ENABLED/invitations"
  rm -f "$ENABLED/epeey"
  if [ "$has_old_domain" = 1 ]; then
    ln -sfn "$AVAIL/invitations-old-domain" "$ENABLED/invitations-old-domain"
    rm -f "$ENABLED/epeey-old-domain"
  fi
}
links_to_new
if ! nginx -t; then
  links_to_old
  die "nginx did not accept the new site. The old links are back; nothing else changed."
fi
# grep -R, not -r: sites-enabled holds symlinks, and -r does not follow them.
if grep -Rqs -e "$OLD" -e '/run/invitations/' "$ENABLED"; then
  grep -Rls -e "$OLD" -e '/run/invitations/' "$ENABLED" || true
  links_to_old
  die "the enabled nginx files above still use the old folder or socket. The old links are back; nothing else changed."
fi
systemctl reload nginx
sleep 1
site="$(curl -s -o /dev/null -w '%{http_code}' --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/" || true)"
api="$(curl -s -o /dev/null -w '%{http_code}' --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/api/me/" || true)"
if [ "$site" != 200 ] || [ "$api" != 401 ]; then
  links_to_old
  nginx -t && systemctl reload nginx
  die "https://$DOMAIN answered $site (page) and $api (API) through nginx. Switched back to the old site."
fi
echo "https://$DOMAIN is served from $NEW."

say "Swap the background worker, then stop the old services"
systemctl stop invitations-q
systemctl enable --now epeey-q
sleep 10   # requests that reached the old gunicorn before the reload get time to finish
systemctl disable --now invitations
systemctl disable invitations-q
# Card renders and uploads that landed in the old folder during the switch.
rsync -a --update "$OLD/media/" "$NEW/media/"

say "A normal deploy from the new folder (proves update.sh works there)"
if ! bash "$NEW/deploy/update.sh"; then
  die "the switch is done and the site runs from $NEW, but this closing deploy failed. Read the output above, then run: bash $NEW/deploy/update.sh"
fi

say "Final checks"
systemctl is-active epeey epeey-q
curl -sI --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/" | head -1
curl -sI --resolve "$OLD_DOMAIN:443:127.0.0.1" "https://$OLD_DOMAIN/i/check" | grep -i '^location' || echo "(no redirect seen from $OLD_DOMAIN; check it by hand)"
left="$(grep -Rls -e "$OLD" -e '/run/invitations/' /etc/nginx/sites-enabled /etc/systemd/system /etc/cron.d /etc/crontab /var/spool/cron 2>/dev/null \
  | grep -v -e '/invitations.service$' -e '/invitations-q.service$' || true)"
if [ -n "$left" ]; then
  printf 'These files still name the old folder or socket; look at them:\n%s\n' "$left"
fi

cat <<MSG

Done. The site runs from $NEW as the services epeey and epeey-q.
Backups of the old units, nginx sites and .env: $BACKUP
Logs: journalctl -u epeey -u epeey-q -f

To go back, while the old folder still exists:
  systemctl disable --now epeey epeey-q
  rsync -a --update $NEW/media/ $OLD/media/
  ln -sfn $AVAIL/invitations $ENABLED/invitations && rm -f $ENABLED/epeey
  ln -sfn $AVAIL/invitations-old-domain $ENABLED/invitations-old-domain && rm -f $ENABLED/epeey-old-domain
  systemctl enable --now invitations invitations-q
  nginx -t && systemctl reload nginx
  (Until you move again, don't run update.sh: it now deploys to $NEW.)

After a few quiet days, remove the old pieces (this deletes them):
  rm -rf $OLD
  rm -f /etc/systemd/system/invitations.service /etc/systemd/system/invitations-q.service && systemctl daemon-reload
  rm -f $AVAIL/invitations $AVAIL/invitations-old-domain /etc/invitations-build.env
  git config --system --unset-all safe.directory '^$OLD\$'
MSG
