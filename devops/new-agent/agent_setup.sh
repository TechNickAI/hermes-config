#!/usr/bin/env bash
# Install one agent under its own Linux user. Run as root, after host_setup.sh.
# Safe to run again: it never replaces the agent's memory, SOUL.md or sign-ins.
#   agent_setup.sh <stage-dir>
#
# The stage directory (root only, removed by the caller) holds:
#   build.env      SLUG HOSTNAME ZONE CDP_PORT BROWSER_PORT SUBNET REPO REF EXTRAS
#   hermes.env     becomes ~/.hermes/.env
#   config.yaml, SOUL.md, host.md
#   skills/, plugins/, backup/, tab_reaper.py, and google/ if this agent gets Google
set -euo pipefail

STAGE="${1:?stage directory}"
cd / # the caller's folder may be unreadable to the agent's user
umask 022 # the caller may be stricter; anything private below sets its own mode
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
# shellcheck source=/dev/null
. "$STAGE/build.env"
: "${SLUG:?}" "${HOSTNAME:?}" "${ZONE:?}" "${CDP_PORT:?}" "${BROWSER_PORT:?}" "${SUBNET:?}"
: "${REPO:?}" "${REF:?}" "${EXTRAS:?}"
HOME_DIR="/home/$SLUG"
HH="$HOME_DIR/.hermes"
CODE="$HH/hermes-agent"
step() { echo "== $*"; }

step "user"
id "$SLUG" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$SLUG"
chmod 700 "$HOME_DIR"
loginctl enable-linger "$SLUG"
AGENT_UID="$(id -u "$SLUG")"
AGENT_GID="$(id -g "$SLUG")"
systemctl start "user@$AGENT_UID.service"
as_agent() {
  runuser -u "$SLUG" -- env -i HOME="$HOME_DIR" USER="$SLUG" LANG=C.UTF-8 \
    PATH="$HOME_DIR/.local/bin:/usr/local/bin:/usr/bin:/bin" HERMES_HOME="$HH" \
    XDG_RUNTIME_DIR="/run/user/$AGENT_UID" "$@"
}
put() { install -o "$SLUG" -g "$SLUG" -m "$1" "$2" "$3"; }
put_once() { [ -e "$3" ] || put "$@"; }

step "code"
as_agent mkdir -p "$HH/onboarding" "$HH/skills" "$HH/plugins" "$HH/backup/logs" \
  "$HOME_DIR/.local/bin" "$HOME_DIR/.config/systemd/user"
chmod 700 "$HH"
if [ ! -d "$CODE/.git" ]; then
  as_agent git clone -q --depth 1 --branch "$REF" "$REPO" "$CODE"
fi
# Without this stamp the first launch swaps in its own interpreter.
if [ ! -f "$CODE/install-stamp.json" ]; then
  printf '{"schemaVersion": 2, "source": "git", "distribution": "fleet", "updateMechanism": "external"}\n' \
    > "$STAGE/install-stamp.json"
  put 644 "$STAGE/install-stamp.json" "$CODE/install-stamp.json"
fi
# Install from the release's lockfile. It carries version overrides that a plain
# "uv pip install" ignores, and it gives every agent the same packages.
if [ ! -x "$CODE/venv/bin/python" ]; then
  as_agent uv venv -q --python 3.14.7 "$CODE/venv"
fi
IFS=, read -ra WANTED <<< "$EXTRAS"
EXTRA_FLAGS=()
for extra in "${WANTED[@]}"; do EXTRA_FLAGS+=(--extra "$extra"); done
as_agent UV_PROJECT_ENVIRONMENT="$CODE/venv" uv sync -q --frozen --inexact --python 3.14.7 --project "$CODE" "${EXTRA_FLAGS[@]}"
as_agent uv pip install -q --python "$CODE/venv/bin/python" pyyaml
printf '#!/bin/sh\nexec %s/venv/bin/python %s/hermes "$@"\n' "$CODE" "$CODE" > "$STAGE/hermes"
put 755 "$STAGE/hermes" "$HOME_DIR/.local/bin/hermes"

step "identity and settings"
# The gateway reads .env only when it starts. Its own token is random on every build,
# so keep the old one and restart only for a real change.
if [ -f "$HH/.env" ]; then
  OLD_TOKEN="$(grep '^HERMES_GATEWAY_TOKEN=' "$HH/.env" || true)"
  [ -z "$OLD_TOKEN" ] || { grep -v '^HERMES_GATEWAY_TOKEN=' "$STAGE/hermes.env"; echo "$OLD_TOKEN"; } > "$STAGE/kept.env"
  [ ! -s "$STAGE/kept.env" ] || mv "$STAGE/kept.env" "$STAGE/hermes.env"
fi
ENV_CHANGED=no
cmp -s "$STAGE/hermes.env" "$HH/.env" || ENV_CHANGED=yes
put 600 "$STAGE/hermes.env" "$HH/.env"
put_once 600 "$STAGE/config.yaml" "$HH/config.yaml"
put_once 600 "$STAGE/SOUL.md" "$HH/SOUL.md"
put 600 "$STAGE/host.md" "$HH/onboarding/host.md"
for kind in skills plugins; do
  [ -d "$STAGE/$kind" ] || continue
  cp -R --update=none "$STAGE/$kind/." "$HH/$kind/"
  chown -R "$SLUG:$SLUG" "$HH/$kind"
done
# Everything above keeps the agent's own edits. The setup guide is ours, so it is refreshed.
rm -rf "$HH/skills/getting-started"
cp -R "$STAGE/skills/getting-started" "$HH/skills/getting-started"
chown -R "$SLUG:$SLUG" "$HH/skills/getting-started"

# The agent improves its own skills as it learns. The setup guide has to stay as shipped.
as_agent "$HOME_DIR/.local/bin/hermes" curator lock getting-started >/dev/null

step "browser"
BROWSER="/srv/agents/$SLUG"
install -d -m 755 /srv/agents # the agent must be able to pass through to its own folder
mkdir -p "$BROWSER/init" "$BROWSER/services" "$BROWSER/profile"
chown "$SLUG:$SLUG" "$BROWSER" "$BROWSER/profile"
chmod 700 "$BROWSER"
cat > "$BROWSER/init/10-socat" <<'EOF'
#!/bin/bash
command -v socat >/dev/null 2>&1 || { apt-get update -qq && apt-get install -y -qq socat >/dev/null; }
EOF
cat > "$BROWSER/services/cdp-bridge" <<'EOF'
#!/bin/bash
until curl -sS --max-time 3 http://127.0.0.1:9222/json/version >/dev/null 2>&1; do sleep 3; done
exec socat TCP-LISTEN:9223,fork,reuseaddr TCP:127.0.0.1:9222
EOF
chmod 755 "$BROWSER/init/10-socat" "$BROWSER/services/cdp-bridge"
docker network inspect "agent-$SLUG" >/dev/null 2>&1 \
  || docker network create --subnet "$SUBNET" "agent-$SLUG" >/dev/null

step "firewall: only this agent reaches its own browser"
# A port on 127.0.0.1 is open to every user on the machine, so separate Linux users are
# not enough. Root covers docker's own proxy. Caddy needs the screen, never the controls.
install -d -m 700 /etc/agents /etc/agents/firewall
CADDY_UID="$(id -u caddy)"
TABLE="agent_${SLUG//-/_}"
cat > "/etc/agents/firewall/$SLUG.nft" <<EOF
table inet $TABLE
delete table inet $TABLE
table inet $TABLE {
  chain out {
    type filter hook output priority 0; policy accept;
    ip daddr 127.0.0.0/8 tcp dport $CDP_PORT meta skuid != { 0, $AGENT_UID } reject
    ip daddr 127.0.0.0/8 tcp dport $BROWSER_PORT meta skuid != { 0, $CADDY_UID } reject
    ip daddr $SUBNET meta skuid != 0 reject
  }
}
EOF
cat > /etc/systemd/system/agents-firewall.service <<'EOF'
[Unit]
Description=Keep agents on this host out of each other's browsers
Before=docker.service
After=nftables.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -ec 'for f in /etc/agents/firewall/*.nft; do /usr/sbin/nft -f "$f"; done'

[Install]
RequiredBy=docker.service
WantedBy=multi-user.target
EOF
nft -c -f "/etc/agents/firewall/$SLUG.nft"
nft -f "/etc/agents/firewall/$SLUG.nft"
systemctl daemon-reload
systemctl enable -q agents-firewall.service

if ! docker inspect "browser-$SLUG" >/dev/null 2>&1; then
  docker run -d --name "browser-$SLUG" --restart unless-stopped --network "agent-$SLUG" \
    --shm-size 1g --memory 3g \
    -e PUID="$AGENT_UID" -e PGID="$AGENT_GID" -e TZ="$ZONE" -e TITLE=Browser \
    -e CHROME_CLI=--remote-debugging-port=9222 \
    -p "127.0.0.1:$BROWSER_PORT:3000" -p "127.0.0.1:$CDP_PORT:9223" \
    -v "$BROWSER/init:/custom-cont-init.d:ro" -v "$BROWSER/services:/custom-services.d:ro" \
    -v "$BROWSER/profile:/config" lscr.io/linuxserver/chromium:latest >/dev/null
fi

step "browser link"
# Caddy must be able to list this folder. If it cannot, the import below matches nothing
# and every browser link is a 404, with no error anywhere.
install -d -m 755 /etc/caddy/agents
KEY_FILE="/etc/agents/$SLUG.browser-key"
[ -s "$KEY_FILE" ] || (umask 077; openssl rand -hex 24 > "$KEY_FILE")
KEY="$(cat "$KEY_FILE")"
cat > "/etc/caddy/agents/$SLUG.caddy" <<EOF
redir /$SLUG/browser /$SLUG/browser/ permanent
handle /$SLUG/browser/* {
  route {
    @link query k=$KEY
    header @link Set-Cookie "browser_$SLUG=$KEY; Max-Age=31536000; Path=/$SLUG/browser; Secure; HttpOnly; SameSite=Lax"
    redir @link /$SLUG/browser/ 302
    @stranger not header_regexp Cookie (^|;\s*)browser_$SLUG=$KEY(;|$)
    respond @stranger "Open the browser link your agent sent you." 401
    uri strip_prefix /$SLUG/browser
    reverse_proxy 127.0.0.1:$BROWSER_PORT
  }
}
EOF
cat > /etc/caddy/Caddyfile <<EOF
$HOSTNAME {
  encode gzip
  import /etc/caddy/agents/*.caddy
  handle {
    respond "Nothing to see here." 404
  }
}
EOF
chown root:caddy "/etc/caddy/agents/$SLUG.caddy"
chmod 640 "/etc/caddy/agents/$SLUG.caddy"
runuser -u caddy -- test -r "/etc/caddy/agents/$SLUG.caddy" \
  || { echo "caddy cannot read its route for $SLUG" >&2; exit 1; }
caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile >/dev/null 2>&1 \
  || { echo "caddy rejected the config" >&2; exit 1; }
systemctl reload caddy
sed -i '/^Browser link:/d' "$HH/onboarding/host.md"
echo "Browser link: https://$HOSTNAME/$SLUG/browser/?k=$KEY" >> "$HH/onboarding/host.md"

if [ -d "$STAGE/google" ]; then
  step "Google tool"
  as_agent mkdir -p -m 700 "$HH/google"
  put 600 "$STAGE/google/client.json" "$HH/google/client.json"
  put 644 "$STAGE/google/google_connect.py" "$HH/google/google_connect.py"
  as_agent bash -s -- "$HH" "$HOME_DIR/.local/bin" /usr/local/lib/gogcli/gog "$CDP_PORT" < "$STAGE/google/setup.sh"
fi

step "services"
put 755 "$STAGE/tab_reaper.py" "$HOME_DIR/.local/bin/tab-reaper"
UNITS="$STAGE/units"
mkdir -p "$UNITS"
cat > "$UNITS/hermes-gateway.service" <<EOF
[Unit]
Description=Hermes gateway ($SLUG)
After=network-online.target
StartLimitIntervalSec=0

[Service]
ExecStart=$CODE/venv/bin/python $CODE/hermes gateway run
WorkingDirectory=$HH
Environment=HERMES_HOME=$HH
Environment=PATH=$HOME_DIR/.local/bin:/usr/local/bin:/usr/bin:/bin
Restart=always
RestartSec=5
TimeoutStopSec=210

[Install]
WantedBy=default.target
EOF
cat > "$UNITS/tab-reaper.service" <<EOF
[Service]
Type=oneshot
Environment=REAPER_CDP=http://127.0.0.1:$CDP_PORT
ExecStart=/usr/bin/python3 $HOME_DIR/.local/bin/tab-reaper
EOF
cat > "$UNITS/tab-reaper.timer" <<'EOF'
[Timer]
OnBootSec=10min
OnUnitActiveSec=10min

[Install]
WantedBy=timers.target
EOF
cat > "$UNITS/agent-backup.service" <<EOF
[Service]
Type=oneshot
ExecStart=/bin/bash $HH/backup/hermes-backup.sh archive
EOF
cat > "$UNITS/agent-backup.timer" <<'EOF'
[Timer]
OnCalendar=*-*-* 03:00:00
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
EOF
for unit in "$UNITS"/*; do
  name="$(basename "$unit")"
  # Hermes rewrites its own unit after the first start; leave that version alone.
  if [ "$name" = hermes-gateway.service ]; then
    put_once 644 "$unit" "$HOME_DIR/.config/systemd/user/$name"
  else
    put 644 "$unit" "$HOME_DIR/.config/systemd/user/$name"
  fi
done
for file in "$STAGE"/backup/*; do
  mode=600
  case "$file" in *.sh) mode=700 ;; esac
  put "$mode" "$file" "$HH/backup/$(basename "$file")"
done
as_agent systemctl --user daemon-reload
[ "$ENV_CHANGED" = no ] || as_agent systemctl --user try-restart hermes-gateway.service
as_agent systemctl --user enable -q --now tab-reaper.timer agent-backup.timer hermes-gateway.service

if [ -f "$STAGE/whatsapp_setup.sh" ]; then
  step "WhatsApp tool"
  as_agent bash -s -- "$(cat "$STAGE/whatsapp_alerts")" < "$STAGE/whatsapp_setup.sh"
fi

if [[ -d "$STAGE/housekeeping" ]]; then
  step "weekly upkeep"
  HK="$(as_agent mktemp -d)" # the agent cannot read the stage folder
  cp "$STAGE"/housekeeping/* "$HK/"
  chown -R "$SLUG:$SLUG" "$HK"
  as_agent python3 "$HK/housekeeping.py" "$HK"
  rm -rf "$HK"
fi

echo "AGENT_INSTALLED $SLUG"
