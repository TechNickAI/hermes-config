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
  restic fail2ban unattended-upgrades docker.io caddy nftables python3-yaml build-essential >/dev/null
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
