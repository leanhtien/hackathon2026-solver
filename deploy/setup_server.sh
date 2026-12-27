#!/usr/bin/env bash
# One-shot setup for a borrowed Linux server - works WITHOUT sudo/root.
# Everything here runs as a regular user: a local venv under $HOME, a
# user-space ngrok binary (no package manager), and either `systemd --user`
# units (if the box has them) or a cron-based auto-start + watchdog as a
# fallback. Nothing needs root at any point.
#
# Prerequisite (do this once, BEFORE running the script): sign up free at
# https://ngrok.com, open the dashboard, copy (1) your Authtoken
# (dashboard -> Your Authtoken) and (2) your assigned free static domain
# (dashboard -> Universal Gateway -> Domains - looks like
# "something-random.ngrok-free.dev"). This domain is fixed per account and
# does NOT change across restarts, unlike Cloudflare's free quick tunnels -
# that's exactly why it's used here: users need one stable link.
#
# Run as: NGROK_AUTHTOKEN=xxx NGROK_DOMAIN=xxx.ngrok-free.dev bash setup_server.sh
# Idempotent: safe to re-run (e.g. after `git pull` to pick up code changes).
set -euo pipefail

: "${NGROK_AUTHTOKEN:?Set NGROK_AUTHTOKEN=<token from https://dashboard.ngrok.com>}"
: "${NGROK_DOMAIN:?Set NGROK_DOMAIN=<your assigned *.ngrok-free.dev domain>}"

REPO_URL="https://github.com/leanhtien/hackathon2026-solver.git"
APP_DIR="$HOME/hackathon-solver"
BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"

echo "== 1/6: checking prerequisites (this script never uses sudo) =="
for cmd in python3 git curl; do
    command -v "$cmd" >/dev/null 2>&1 || {
        echo "Missing '$cmd', and this script has no sudo to install it."
        echo "Ask whoever administers this server to install it, then re-run."
        exit 1
    }
done
if ! python3 -m venv "$APP_DIR.venvtest" >/dev/null 2>&1; then
    echo "python3 -m venv failed - the python3-venv package may be missing"
    echo "system-wide. Ask the server admin to install it, then re-run."
    exit 1
fi
rm -rf "$APP_DIR.venvtest"

echo "== 2/6: fetch/update code =="
if [ -d "$APP_DIR/.git" ]; then
    git -C "$APP_DIR" pull
else
    git clone "$REPO_URL" "$APP_DIR"
fi

echo "== 3/6: python venv + deps =="
cd "$APP_DIR"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt -q

echo "== 4/6: ngrok (user-space binary, no package manager / sudo) =="
if ! command -v ngrok >/dev/null 2>&1 && [ ! -x "$BIN_DIR/ngrok" ]; then
    ARCH=$(uname -m)
    if [ "$ARCH" != "x86_64" ]; then
        echo "This script only auto-installs ngrok for x86_64 (got: $ARCH)."
        echo "Download manually for your arch from https://ngrok.com/download/linux"
        echo "into $BIN_DIR, then re-run this script."
        exit 1
    fi
    curl -fsSL https://bin.ngrok.com/c/bNyj1mQVY4c/ngrok-v3-stable-linux-amd64.tgz \
        | tar -xz -C "$BIN_DIR"
fi
export PATH="$BIN_DIR:$PATH"
grep -qxF 'export PATH="$HOME/.local/bin:$PATH"' "$HOME/.bashrc" 2>/dev/null || \
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
NGROK_BIN="$(command -v ngrok || echo "$BIN_DIR/ngrok")"
"$NGROK_BIN" config add-authtoken "$NGROK_AUTHTOKEN"

echo "== 5/6: auto-start + auto-restart, without sudo =="
if systemctl --user status >/dev/null 2>&1; then
    echo "   -> systemd --user is available here, using it"
    mkdir -p "$HOME/.config/systemd/user"
    cat > "$HOME/.config/systemd/user/hackathon-api.service" <<EOF
[Unit]
Description=IT Hackathon 2026 nesting solver API
After=network.target

[Service]
Type=simple
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/uvicorn api:app --host 0.0.0.0 --port 8000
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
EOF
    cat > "$HOME/.config/systemd/user/hackathon-tunnel.service" <<EOF
[Unit]
Description=ngrok tunnel for hackathon-api (stable domain)
After=hackathon-api.service

[Service]
Type=simple
ExecStart=$NGROK_BIN http --url=$NGROK_DOMAIN 8000
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
    systemctl --user enable --now hackathon-api hackathon-tunnel
    if loginctl enable-linger "$(whoami)" 2>/dev/null; then
        echo "   -> linger enabled: these keep running after you log out / across reboot"
    else
        echo "   -> WARNING: could not enable linger (this account may lack permission)."
        echo "      Without it, these stop when your SSH session ends. Ask the admin to run:"
        echo "      loginctl enable-linger $(whoami)"
    fi
    echo "Status: systemctl --user status hackathon-api hackathon-tunnel"
else
    echo "   -> systemd --user not available here, using cron + a watchdog instead"
    mkdir -p "$APP_DIR/deploy/logs"
    START_SCRIPT="$APP_DIR/deploy/start_all.sh"
    cat > "$START_SCRIPT" <<EOF
#!/usr/bin/env bash
cd "$APP_DIR"
pgrep -f "uvicorn api:app" >/dev/null || nohup "$APP_DIR/.venv/bin/uvicorn" api:app --host 0.0.0.0 --port 8000 >> "$APP_DIR/deploy/logs/api.log" 2>&1 &
pgrep -f "ngrok http" >/dev/null || nohup "$NGROK_BIN" http --url=$NGROK_DOMAIN 8000 >> "$APP_DIR/deploy/logs/tunnel.log" 2>&1 &
EOF
    chmod +x "$START_SCRIPT"
    bash "$START_SCRIPT"
    (crontab -l 2>/dev/null | grep -vF "$START_SCRIPT"; \
     echo "* * * * * $START_SCRIPT >> $APP_DIR/deploy/logs/watchdog.log 2>&1"; \
     echo "@reboot sleep 20 && $START_SCRIPT >> $APP_DIR/deploy/logs/watchdog.log 2>&1") \
        | crontab -
    echo "   -> cron watchdog installed: checks every minute, restarts both on crash or boot"
fi

echo "== 6/6: done =="
sleep 5
curl -s http://127.0.0.1:8000/health && echo || echo "API not responding yet - check the logs noted above."
echo "---"
echo "Public HTTPS URL (should always be, stable across restarts): https://$NGROK_DOMAIN"
