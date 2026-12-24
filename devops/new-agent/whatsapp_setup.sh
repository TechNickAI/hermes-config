#!/usr/bin/env bash
# Give one agent the WhatsApp tool, its background sync and its half-hourly check.
# Run as the agent, on Linux or macOS. The owner links their phone later, in chat.
# Safe to run again: it never touches a linked account.
set -euo pipefail
: "${HERMES_HOME:?}"
BIN="$HOME/.local/bin"
SKILL="$HERMES_HOME/skills/whatsapp"

# The agent owns this copy, so its weekly update can replace it. WhatsApp rejects old ones.
VERSION=0.28.0
case "$(uname -sm)" in
  "Linux aarch64") FILE=linux_arm64 SHA=3cd1781b70980b78e0f1086b11fed28db6193311870ccf1118520a6d87ee1521 ;;
  "Linux x86_64") FILE=linux_amd64 SHA=cda688e7381c047c7cb2d4ad1dcedb8f52c91ad3086ea8a5f3a7a2ba77f01e1d ;;
  "Darwin arm64") FILE=darwin_arm64 SHA=98ecb5ac8dfd7c12cc62d4ced25e15f43feac60df3b4e654646bd23b94eadec3 ;;
  "Darwin x86_64") FILE=darwin_amd64 SHA=0baa5e997cf5beb301379ec4423eacdfa9a70d383d4bc76ffb06301028cef60a ;;
  *) echo "no wacli build for this computer" >&2; exit 1 ;;
esac
if [ ! -x "$BIN/wacli" ]; then
  WORK="$(mktemp -d)"
  curl -fsSL -o "$WORK/wacli.tar.gz" \
    "https://github.com/openclaw/wacli/releases/download/v$VERSION/wacli_${VERSION}_$FILE.tar.gz"
  if command -v sha256sum >/dev/null; then SUM=(sha256sum); else SUM=(shasum -a 256); fi
  echo "$SHA  $WORK/wacli.tar.gz" | "${SUM[@]}" -c - >/dev/null
  tar -C "$WORK" -xzf "$WORK/wacli.tar.gz"
  install -m 755 "$(find "$WORK" -type f -name wacli)" "$BIN/wacli"
  rm -rf "$WORK"
fi

# Installed but not started: there is nothing to sync until the owner links their phone.
SYNC=(sync --follow --refresh-contacts --refresh-groups --max-reconnect 10m --stale-threshold 2m --events)
if [ "$(uname -s)" = Darwin ]; then
  mkdir -p "$HOME/Library/Logs/wacli"
  /usr/bin/python3 - "$BIN/wacli" "${SYNC[@]}" <<'EOF'
import pathlib, plistlib, sys
home = pathlib.Path.home()
logs = home / "Library/Logs/wacli"
job = {"Label": "com.wacli.sync", "ProgramArguments": sys.argv[1:], "KeepAlive": True, "ThrottleInterval": 30,
       "StandardOutPath": str(logs / "sync.log"), "StandardErrorPath": str(logs / "sync.err.log")}
(home / "Library/LaunchAgents/com.wacli.sync.plist").write_bytes(plistlib.dumps(job))
EOF
else
  cat > "$HOME/.config/systemd/user/wacli-sync.service" <<EOF
[Unit]
Description=WhatsApp sync
StartLimitIntervalSec=0

[Service]
ExecStart=$BIN/wacli ${SYNC[*]}
Restart=always
RestartSec=30
TimeoutStopSec=30
KillSignal=SIGINT
UMask=0077

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable -q wacli-sync.service
fi

mkdir -p "$HERMES_HOME/scripts"
cp "$SKILL/scripts/wacli_keepalive.py" "$HERMES_HOME/scripts/wacli_keepalive.py"
if ! grep -qs '"wacli-keepalive"' "$HERMES_HOME/cron/jobs.json"; then
  "$BIN/hermes" cron create --name wacli-keepalive --no-agent --script wacli_keepalive.py \
    --deliver "${1:?where failures go, like telegram:1001}" '*/30 * * * *' </dev/null >/dev/null
fi
echo "whatsapp ready to link"
