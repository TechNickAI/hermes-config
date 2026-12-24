#!/usr/bin/env bash
# Install one agent in its owner's account on their Mac, after mac_host_setup.sh.
# Safe to run again: it never replaces the agent's memory, SOUL.md or sign-ins.
#   mac_agent_setup.sh <stage-dir>
# The stage directory is the one agent_setup.sh describes.
set -euo pipefail
STAGE="${1:?stage directory}"
STAGE="$(cd "$STAGE" && pwd)"
cd "$HOME"
umask 077
# shellcheck source=/dev/null
. "$STAGE/build.env"
: "${SLUG:?}" "${CDP_PORT:?}" "${REPO:?}" "${REF:?}" "${EXTRAS:?}"
export HERMES_HOME="$HOME/.hermes"
HH="$HERMES_HOME"
CODE="$HH/hermes-agent"
BIN="$HOME/.local/bin"
AGENTS="$HOME/Library/LaunchAgents"
export PATH="$BIN:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
GUI="gui/$(id -u)"
step() { echo "== $*"; }
put_once() { [ -e "$3" ] || install -m "$1" "$2" "$3"; }

[ "$(id -u)" != 0 ] || { echo "run as the owner, not root" >&2; exit 1; }
launchctl print "$GUI" >/dev/null 2>&1 || { echo "sign in on the Mac's own screen first" >&2; exit 1; }
# A Hermes the owner already uses is theirs. Never build over it.
if [ -e "$HH/config.yaml" ] && [ "$(cat "$HH/onboarding/built-for" 2>/dev/null)" != "$SLUG" ]; then
  echo "$HH already holds a Hermes that this builder did not make; stopping" >&2
  exit 1
fi

step "code"
mkdir -p "$HH/onboarding" "$HH/skills" "$HH/plugins" "$HH/backup/logs" "$HH/logs" "$AGENTS" "$BIN"
echo "$SLUG" > "$HH/onboarding/built-for"
[ -d "$CODE/.git" ] || git clone -q --depth 1 --branch "$REF" "$REPO" "$CODE"
[ -f "$CODE/install-stamp.json" ] \
  || printf '{"schemaVersion": 2, "source": "git", "distribution": "fleet", "updateMechanism": "external"}\n' \
    > "$CODE/install-stamp.json"
[ -x "$CODE/venv/bin/python" ] || uv venv -q --python 3.14.7 "$CODE/venv"
EXTRA_FLAGS=()
while read -r extra; do EXTRA_FLAGS+=(--extra "$extra"); done < <(tr ',' '\n' <<< "$EXTRAS")
UV_PROJECT_ENVIRONMENT="$CODE/venv" uv sync -q --frozen --inexact --python 3.14.7 --project "$CODE" "${EXTRA_FLAGS[@]}"
uv pip install -q --python "$CODE/venv/bin/python" pyyaml
printf '#!/bin/sh\nexec "%s/venv/bin/python" "%s/hermes" "$@"\n' "$CODE" "$CODE" > "$STAGE/hermes"
install -m 755 "$STAGE/hermes" "$BIN/hermes"

step "identity and settings"
if [ -f "$HH/.env" ]; then
  OLD_TOKEN="$(grep '^HERMES_GATEWAY_TOKEN=' "$HH/.env" || true)"
  if [ -n "$OLD_TOKEN" ]; then
    { grep -v '^HERMES_GATEWAY_TOKEN=' "$STAGE/hermes.env"; echo "$OLD_TOKEN"; } > "$STAGE/kept.env"
    mv "$STAGE/kept.env" "$STAGE/hermes.env"
  fi
fi
ENV_CHANGED=no
cmp -s "$STAGE/hermes.env" "$HH/.env" || ENV_CHANGED=yes
install -m 600 "$STAGE/hermes.env" "$HH/.env"
put_once 600 "$STAGE/config.yaml" "$HH/config.yaml"
put_once 600 "$STAGE/SOUL.md" "$HH/SOUL.md"
install -m 600 "$STAGE/host.md" "$HH/onboarding/host.md"
rm -rf "$HH/skills/getting-started" # the one skill that is ours to refresh
for kind in skills plugins; do
  cp -Rn "$STAGE/$kind/." "$HH/$kind/" || true # cp reports files it kept as a failure
done
test -f "$HH/skills/getting-started/SKILL.md"
hermes curator lock getting-started >/dev/null
for file in "$STAGE"/backup/*; do
  mode=600
  case "$file" in *.sh) mode=700 ;; esac
  install -m "$mode" "$file" "$HH/backup/$(basename "$file")"
done
install -m 755 "$STAGE/tab_reaper.py" "$BIN/tab-reaper"

if [ -d "$STAGE/google" ]; then
  step "Google tool"
  mkdir -p "$HH/google"
  install -m 600 "$STAGE/google/client.json" "$HH/google/client.json"
  install -m 644 "$STAGE/google/google_connect.py" "$HH/google/google_connect.py"
  bash "$STAGE/google/setup.sh" "$HH" "$BIN" "$HOME/.local/opt/gogcli/gog" "$CDP_PORT"
fi

step "background jobs"
# job <name> <json of its schedule> <program> [args...]
job() {
  local label="ai.hermes.agent-$1" schedule="$2" plist
  shift 2
  plist="$AGENTS/$label.plist"
  LABEL="$label" SCHEDULE="$schedule" LOGS="$HH/logs" CDP_PORT="$CDP_PORT" \
    /usr/bin/python3 - "$STAGE/job.plist" "$@" <<'EOF'
import json, os, plistlib, sys
log = f"{os.environ['LOGS']}/{os.environ['LABEL']}.log"
job = {
    "Label": os.environ["LABEL"],
    "ProgramArguments": sys.argv[2:],
    "StandardOutPath": log,
    "StandardErrorPath": log,
    "EnvironmentVariables": {
        "PATH": os.environ["PATH"],
        "REAPER_CDP": f"http://127.0.0.1:{os.environ['CDP_PORT']}",
    },
    **json.loads(os.environ["SCHEDULE"]),
}
with open(sys.argv[1], "wb") as file:
    plistlib.dump(job, file)
EOF
  if cmp -s "$STAGE/job.plist" "$plist" && launchctl print "$GUI/$label" >/dev/null 2>&1; then return; fi
  launchctl bootout "$GUI/$label" 2>/dev/null || true
  install -m 644 "$STAGE/job.plist" "$plist"
  for _ in 1 2 3 4 5; do # an unload can still be finishing
    launchctl bootstrap "$GUI" "$plist" 2>/dev/null && return
    sleep 2
  done
  echo "could not start $label" >&2
  exit 1
}
# A separate Chrome with its own sign-ins. It stays out of sight until a page opens.
# Its folder is outside ~/.hermes because its cookies cannot be restored on another Mac.
job browser '{"RunAtLoad": true, "KeepAlive": true, "ThrottleInterval": 15}' \
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" "--user-data-dir=$HOME/.hermes-browser" \
  "--remote-debugging-port=$CDP_PORT" --no-first-run --no-default-browser-check --no-startup-window
job tabs '{"StartInterval": 600}' /usr/bin/python3 "$BIN/tab-reaper"
job backup '{"StartCalendarInterval": {"Hour": 3, "Minute": 10}}' /bin/bash "$HH/backup/hermes-backup.sh" archive

step "gateway"
# Called over SSH, Hermes would start this in the background session, where macOS cannot
# show the owner a permission question. Write the job only, then load it where they sign in.
GATEWAY="$GUI/ai.hermes.gateway"
if ! launchctl print "$GATEWAY" >/dev/null 2>&1; then
  launchctl bootout "user/$(id -u)/ai.hermes.gateway" 2>/dev/null || true
  hermes gateway install --no-start-now --start-on-login < /dev/null >/dev/null
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    launchctl bootstrap "$GUI" "$AGENTS/ai.hermes.gateway.plist" 2>/dev/null && break
    sleep 3
  done
elif [ "$ENV_CHANGED" = yes ]; then
  launchctl kickstart -k "$GATEWAY"
fi
launchctl print "$GATEWAY" >/dev/null

if [ -f "$STAGE/whatsapp_setup.sh" ]; then
  step "WhatsApp tool"
  bash "$STAGE/whatsapp_setup.sh" "$(cat "$STAGE/whatsapp_alerts")"
fi

if [[ -d "$STAGE/housekeeping" ]]; then
  step "weekly upkeep"
  /usr/bin/python3 "$STAGE/housekeeping/housekeeping.py" "$STAGE/housekeeping"
fi

echo "AGENT_INSTALLED $SLUG"
