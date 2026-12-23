#!/usr/bin/env bash
# Give one agent its own Google tool. Runs as the agent's user on a server or a Mac.
#   setup.sh <hermes-home> <bin-dir> <gog-binary> <cdp-port>
# Expects client.json and google_connect.py in <hermes-home>/google. Safe to run again.
set -euo pipefail
umask 077
G="$1/google"
BIN="$2"
BINARY="$3"
PORT="$4"

if [ -e "$BIN/gog" ] && ! grep -qF "GOG_HOME=\"$G\"" "$BIN/gog"; then
  echo "$BIN/gog belongs to someone else; stopping" >&2
  exit 1
fi

# A file keyring, because neither a server nor a background job on a Mac can unlock the
# system one. It lives in the agent's folder, so backups carry the sign-in.
[ -s "$G/keyring-password" ] || openssl rand -hex 32 > "$G/keyring-password"
cat > "$BIN/gog" <<EOF
#!/bin/sh
export GOG_HOME="$G" GOG_KEYRING_BACKEND=file
GOG_KEYRING_PASSWORD="\$(cat "$G/keyring-password")"
export GOG_KEYRING_PASSWORD
exec "$BINARY" "\$@"
EOF
cat > "$BIN/google-connect" <<EOF
#!/bin/sh
export GOOGLE_CDP="http://127.0.0.1:$PORT" GOOGLE_GOG="$BIN/gog"
exec /usr/bin/python3 "$G/google_connect.py" "\$@"
EOF
chmod 755 "$BIN/gog" "$BIN/google-connect"
"$BIN/gog" auth credentials set "$G/client.json" >/dev/null 2>&1 \
  || { echo "gog rejected the Google client file" >&2; exit 1; }
rm -f "$G/client.json"
