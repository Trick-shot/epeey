# Deploying

## Fastest: the bootstrap script (fresh Ubuntu 22.04 or 24.04)

Point DNS for your domain at the server, then as root:

```bash
curl -fsSL https://raw.githubusercontent.com/Trick-shot/epeey/main/deploy/bootstrap.sh \
  | sudo DOMAIN=epeey.tz OWNER_EMAIL=you@example.com SEED_DEMO=1 bash
```

It installs MySQL, Nginx, Node and Python, clones the `main` branch into `/var/www/projects/epeey` (override with `APP_DIR=...`), writes `.env` with generated secrets, migrates, builds the frontend, starts the gunicorn and worker services, gets a Let's Encrypt certificate, creates the platform owner (prints the password once) and, with `SEED_DEMO=1`, loads the demo workspace. Pass `BEEM_API_KEY=... BEEM_SECRET_KEY=... BEEM_SENDER_ID=...` to send real SMS; without them the console provider logs messages instead of sending.

Re-running the script is safe; it updates in place and keeps `.env`.

Afterwards: `sudo bash /var/www/projects/epeey/deploy/update.sh` pulls and restarts. Add the repo secrets `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY` and every push to `main` deploys itself through `.github/workflows/deploy.yml`.

Logs: `journalctl -u epeey -u epeey-q -f`. Beem delivery reports: set the DLR URL in the Beem dashboard to `https://<domain>/api/webhooks/delivery/`.

## By hand

Ubuntu server, MySQL, Nginx, Gunicorn, django-q worker. Everything lives in `/var/www/projects/epeey` (override with `APP_DIR=...`).

```bash
sudo apt install python3.12-venv mysql-server nginx certbot python3-certbot-nginx
sudo mkdir -p /var/www/projects/epeey && sudo chown www-data:www-data /var/www/projects/epeey
sudo -u www-data git clone -b main https://github.com/Trick-shot/epeey /var/www/projects/epeey
cd /var/www/projects/epeey
sudo -u www-data python3 -m venv .venv
sudo -u www-data .venv/bin/pip install -r requirements.txt
sudo -u www-data cp .env.example .env   # then edit: SECRET_KEY, FIELD_ENCRYPTION_KEY, MYSQL_*, BEEM_*, SITE_URL, ALLOWED_HOSTS, DEBUG=False
sudo -u www-data .venv/bin/python manage.py migrate
sudo -u www-data .venv/bin/python manage.py collectstatic --noinput
sudo -u www-data .venv/bin/python manage.py createsuperuser
# The unit and nginx files are templates: /srv/epeey stands for the app folder.
sed 's#/srv/epeey#/var/www/projects/epeey#g' deploy/gunicorn.service | sudo tee /etc/systemd/system/epeey.service >/dev/null
sed 's#/srv/epeey#/var/www/projects/epeey#g' deploy/qcluster.service | sudo tee /etc/systemd/system/epeey-q.service >/dev/null
sudo systemctl daemon-reload && sudo systemctl enable --now epeey epeey-q
sed 's#/srv/epeey#/var/www/projects/epeey#g' deploy/nginx.conf | sudo tee /etc/nginx/sites-available/epeey >/dev/null && sudo ln -s /etc/nginx/sites-available/epeey /etc/nginx/sites-enabled/
sudo certbot --nginx -d epeey.tz -d www.epeey.tz
sudo nginx -t && sudo systemctl reload nginx
```

MySQL: `CREATE DATABASE invitations CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;` and a user with rights on it. (The database kept its name from before the rename to Epeey; `bootstrap.sh` uses the same.)

Beem delivery reports: point the DLR URL in the Beem dashboard to `https://epeey.tz/api/webhooks/delivery/`.

Updating: `git pull`, `pip install -r requirements.txt`, `manage.py migrate`, `collectstatic`, `systemctl restart epeey epeey-q` (or `sudo bash deploy/update.sh`, which does all of it).
