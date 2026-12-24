#!/usr/bin/env bash
# Prepare a fresh Ubuntu 24.04 server to hold one or more agents. Run as root.
# Safe to run again: every step checks or overwrites its own file.
#   host_setup.sh <short-hostname> <timezone> [swap-gb]
set -euo pipefail

HOST_NAME="${1:?short hostname}"
ZONE="${2:?timezone}"
SWAP_GB="${3:-4}"
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
step() { echo "== $*"; }

step "name and clock"
hostnamectl set-hostname "$HOST_NAME"
grep -q "127.0.1.1 $HOST_NAME" /etc/hosts || echo "127.0.1.1 $HOST_NAME" >> /etc/hosts
timedatectl set-timezone "$ZONE"

step "swap"
if [ ! -f /swapfile ]; then
  fallocate -l "${SWAP_GB}G" /swapfile
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
fi
grep -q '^/swapfile ' /proc/swaps || swapon /swapfile
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
echo 'vm.swappiness=10' > /etc/sysctl.d/90-agents.conf
sysctl -q --system

step "packages"
APT=(apt-get -qq -o DPkg::Lock::Timeout=300)
"${APT[@]}" update
"${APT[@]}" install -y ca-certificates curl gnupg git jq sqlite3 socat ffmpeg pandoc ripgrep fd-find bat \
  restic gh fail2ban unattended-upgrades docker.io caddy nftables python3-yaml build-essential >/dev/null
# So an agent can look at the documents it makes before handing them over.
"${APT[@]}" install -y --no-install-recommends libreoffice-writer-nogui libreoffice-calc-nogui \
  libreoffice-impress-nogui poppler-utils fonts-liberation >/dev/null
systemctl enable --now docker caddy fail2ban unattended-upgrades >/dev/null 2>&1

step "ssh: keys only"
cat > /etc/ssh/sshd_config.d/10-agents.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
X11Forwarding no
EOF
sshd -t
systemctl reload ssh

step "fail2ban"
cat > /etc/fail2ban/jail.local <<'EOF'
[DEFAULT]
bantime  = 1h
findtime = 10m
maxretry = 5
ignoreip = 127.0.0.1/8 ::1

[sshd]
enabled  = true
port     = ssh
logpath  = %(sshd_log)s
backend  = %(sshd_backend)s
maxretry = 3
bantime  = 24h
EOF
systemctl restart fail2ban

step "node"
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 22 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x -o /root/nodesource.sh
  bash /root/nodesource.sh >/dev/null
  "${APT[@]}" install -y nodejs >/dev/null
fi

step "uv, for every user"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh \
  | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh >/dev/null

step "Google tool, for agents that are given one"
GOG=0.50.1
case "$(dpkg --print-architecture)" in
  arm64) GOG_FILE="gogcli_${GOG}_linux_arm64.tar.gz" GOG_SHA=158d497866baa8a915fda5266edc64c227260478e3eb6509f5c4d5ac81a16f83 ;;
  amd64) GOG_FILE="gogcli_${GOG}_linux_amd64.tar.gz" GOG_SHA=cf1607e54111459a5c5724c6e4e23dcf90d741ef60040b4d34e49792a06c4308 ;;
  *) echo "no gog build for this processor" >&2; exit 1 ;;
esac
if [ ! -x "/usr/local/lib/gogcli-$GOG/gog" ]; then
  GOG_WORK="$(mktemp -d)"
  curl -fsSL -o "$GOG_WORK/gog.tar.gz" "https://github.com/steipete/gogcli/releases/download/v$GOG/$GOG_FILE"
  echo "$GOG_SHA  $GOG_WORK/gog.tar.gz" | sha256sum -c - >/dev/null
  tar -C "$GOG_WORK" -xzf "$GOG_WORK/gog.tar.gz"
  install -D -m 755 "$GOG_WORK/gog" "/usr/local/lib/gogcli-$GOG/gog"
  rm -rf "$GOG_WORK"
fi
ln -sfn "gogcli-$GOG" /usr/local/lib/gogcli

step "WhatsApp and video tools"
WACLI=0.28.0
case "$(dpkg --print-architecture)" in
  arm64) WACLI_ARCH=arm64 WACLI_SHA=3cd1781b70980b78e0f1086b11fed28db6193311870ccf1118520a6d87ee1521 YTDLP=yt-dlp_linux_aarch64 ;;
  amd64) WACLI_ARCH=amd64 WACLI_SHA=cda688e7381c047c7cb2d4ad1dcedb8f52c91ad3086ea8a5f3a7a2ba77f01e1d YTDLP=yt-dlp_linux ;;
esac
if [[ "$(/usr/local/bin/wacli --version 2>/dev/null)" != *"$WACLI"* ]]; then
  WORK="$(mktemp -d)"
  curl -fsSL -o "$WORK/wacli.tar.gz" \
    "https://github.com/openclaw/wacli/releases/download/v$WACLI/wacli_${WACLI}_linux_$WACLI_ARCH.tar.gz"
  echo "$WACLI_SHA  $WORK/wacli.tar.gz" | sha256sum -c - >/dev/null
  tar -C "$WORK" -xzf "$WORK/wacli.tar.gz"
  install -m 755 "$(find "$WORK" -type f -name wacli)" /usr/local/bin/wacli
  rm -rf "$WORK"
fi
curl -fsSL -o /usr/local/bin/yt-dlp "https://github.com/yt-dlp/yt-dlp/releases/latest/download/$YTDLP"
chmod 755 /usr/local/bin/yt-dlp

step "new home folders are private"
sed -i 's/^HOME_MODE.*/HOME_MODE 0700/' /etc/login.defs
grep -q '^HOME_MODE' /etc/login.defs || echo 'HOME_MODE 0700' >> /etc/login.defs

step "browser image"
# The registry rate-limits now and then, and a retry shortly after works.
for attempt in 1 2 3 4 5; do
  docker pull -q lscr.io/linuxserver/chromium:latest && break
  [ "$attempt" = 5 ] && { echo "could not download the browser image" >&2; exit 1; }
  sleep $((attempt * 10))
done

echo "HOST_READY"
