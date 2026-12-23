#!/usr/bin/env bash
# Prepare the owner's own Mac. Run as the owner, who types their password once.
# Safe to run again. macOS ships bash 3.2, so keep to what that supports.
set -euo pipefail
umask 022
RESTIC=0.20.0
RESTIC_SHA=0962c515acd9fb6937a658e9d8505200f72a6a0c6a2d334c0290b8002377dfb7
GOG=0.50.1
GOG_SHA=4f4e8ca29978e28c654f5e17875c8c720406fd092e9e6df00c1e3a5711b46fb2
BIN="$HOME/.local/bin"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
step() { echo "== $*"; }

[ "$(uname -sm)" = "Darwin arm64" ] || { echo "this needs a Mac with Apple silicon" >&2; exit 1; }
[ "$(id -u)" != 0 ] || { echo "run as the owner, not root" >&2; exit 1; }
[ "$(stat -f %Su /dev/console)" = "$(id -un)" ] \
  || { echo "sign in to $(id -un) on the Mac's own screen first" >&2; exit 1; }
if ! sudo -n true 2>/dev/null; then
  echo "Your Mac password is needed once, for the settings below. Nothing shows as you type."
  sudo -v
fi
mkdir -p "$BIN"

step "stay awake, and start again after a power cut"
sudo pmset -a sleep 0 autorestart 1 >/dev/null

step "Apple's command line tools (several minutes the first time)"
if ! xcode-select -p >/dev/null 2>&1; then
  # softwareupdate lists the tools only while this file exists.
  FLAG=/tmp/.com.apple.dt.CommandLineTools.installondemand.in-progress
  touch "$FLAG"
  LABEL="$(softwareupdate -l 2>/dev/null | sed -n 's/^\* Label: \(Command Line Tools.*\)$/\1/p' | sort -V | tail -1)"
  [ -n "$LABEL" ] || { echo "Apple offered no command line tools; run xcode-select --install on the Mac" >&2; exit 1; }
  sudo softwareupdate -i "$LABEL" >/dev/null
  rm -f "$FLAG"
  xcode-select -p >/dev/null
fi

step "Chrome"
if [ ! -d "/Applications/Google Chrome.app" ]; then
  curl -fsSL -o "$WORK/chrome.dmg" https://dl.google.com/chrome/mac/universal/stable/GGRO/googlechrome.dmg
  mkdir "$WORK/chrome"
  hdiutil attach -quiet -nobrowse -readonly -mountpoint "$WORK/chrome" "$WORK/chrome.dmg"
  # Not --strict: it objects to Finder metadata on Google's own disk image.
  if codesign --verify -R='anchor apple generic and certificate leaf[subject.OU] = "EQHXZ8M8AV"' \
    "$WORK/chrome/Google Chrome.app"; then
    ditto "$WORK/chrome/Google Chrome.app" "/Applications/Google Chrome.app"
  fi
  hdiutil detach -quiet "$WORK/chrome"
  [ -d "/Applications/Google Chrome.app" ] || { echo "the Chrome download was not signed by Google" >&2; exit 1; }
fi

step "uv, restic and the Google tool"
[ -x "$BIN/uv" ] || curl -LsSf https://astral.sh/uv/install.sh \
  | env UV_INSTALL_DIR="$BIN" UV_NO_MODIFY_PATH=1 sh >/dev/null
if [ ! -x "$BIN/restic" ]; then
  curl -fsSL -o "$WORK/restic.bz2" \
    "https://github.com/restic/restic/releases/download/v$RESTIC/restic_${RESTIC}_darwin_arm64.bz2"
  echo "$RESTIC_SHA  $WORK/restic.bz2" | shasum -a 256 -c - >/dev/null
  bunzip2 "$WORK/restic.bz2"
  install -m 755 "$WORK/restic" "$BIN/restic"
fi
GOG_DIR="$HOME/.local/opt/gogcli"
if [ "$("$GOG_DIR/gog" --version 2>/dev/null | cut -d' ' -f1)" != "v$GOG" ]; then
  curl -fsSL -o "$WORK/gog.tar.gz" \
    "https://github.com/steipete/gogcli/releases/download/v$GOG/gogcli_${GOG}_darwin_arm64.tar.gz"
  echo "$GOG_SHA  $WORK/gog.tar.gz" | shasum -a 256 -c - >/dev/null
  tar -C "$WORK" -xzf "$WORK/gog.tar.gz"
  mkdir -p "$GOG_DIR"
  install -m 755 "$WORK/gog" "$GOG_DIR/gog"
fi

if [[ "$(fdesetup status)" == *"FileVault is On"* ]]; then
  echo "NOTE  FileVault is on: after a power cut, someone must sign in before the agent is back."
fi
echo "HOST_READY"
