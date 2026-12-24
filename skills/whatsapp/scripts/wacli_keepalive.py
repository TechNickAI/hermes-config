#!/usr/bin/env python3
"""Keep the WhatsApp sync running (macOS launchd or Linux systemd).

Runs from the agent's own Hermes scheduler as a no_agent script,
every 30 minutes. Stdout is EMPTY unless something needs a human (no_agent:
empty stdout = nothing delivered).

What it does each tick:
  1. Reads `wacli --json doctor` (read-only, never takes the store lock).
  2. If the WhatsApp session is logged out / not paired: writes state and
     stops the sync. No auto-auth (a QR scan
     on the owner's phone is the only fix).
  3. If paired but the sync daemon is not running, or has been silent past
     STALE_MIN with no connected event, or WhatsApp rejected the client (405):
     restarts the sync daemon (launchctl kickstart -k / systemctl restart).
     On 405 it upgrades wacli first (brew upgrade on macOS).
  4. Writes ~/.hermes/jobstate/wacli/keepalive.json (atomic).

Prints only when a restart did NOT bring sync back (needs the operator), never for
"owner must re-link" (the agent tells them when it next looks).
"""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
os.environ["PATH"] = ":".join([
    "/opt/homebrew/bin", "/usr/local/bin", str(HOME / ".local/bin"),
    "/usr/bin", "/bin", "/usr/sbin", "/sbin", os.environ.get("PATH", "")])
os.environ.pop("WACLI_READONLY", None)
MAC = platform.system() == "Darwin"
STATE_DIR = HOME / ".hermes/jobstate/wacli"
STATE = STATE_DIR / "keepalive.json"
LABEL = "com.wacli.sync"
UNIT = "wacli-sync.service"
STALE_MIN = int(os.environ.get("WACLI_STALE_MIN", "180"))
NOW = time.time()


def sh(argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return "TIMEOUT", "", ""
    except FileNotFoundError as e:
        return "NOTFOUND", "", str(e)


def wacli():
    return shutil.which("wacli")


def doctor():
    rc, out, err = sh([wacli(), "--json", "--read-only", "doctor"], timeout=30)
    try:
        d = json.loads(out)
        return d.get("data") or d
    except Exception:
        # very old wacli: no --read-only / --json shape
        rc, out, err = sh([wacli(), "doctor", "--json"], timeout=30)
        try:
            d = json.loads(out)
            return d.get("data") or d
        except Exception:
            return {"_raw": (out + err)[-300:]}


def daemon_pid():
    """PID of the long-running sync process, or None."""
    rc, out, _ = sh(["ps", "-axo", "pid=,command="] if MAC else ["ps", "-eo", "pid=,args="])
    for line in out.splitlines():
        if re.search(r"wacli\s+sync\b.*--follow|wacli\s+sync\s*$|wacli_sync\.py", line):
            return int(line.split()[0])
    return None


def service_present():
    if MAC:
        return (HOME / "Library/LaunchAgents" / f"{LABEL}.plist").exists()
    rc, out, _ = sh(["systemctl", "--user", "cat", UNIT])
    return rc == 0


def restart():
    if MAC:
        uid = os.getuid()
        plist = HOME / "Library/LaunchAgents" / f"{LABEL}.plist"
        rc, _, _ = sh(["launchctl", "print", f"gui/{uid}/{LABEL}"])
        if rc != 0:
            sh(["launchctl", "bootstrap", f"gui/{uid}", str(plist)])
        return sh(["launchctl", "kickstart", "-k", f"gui/{uid}/{LABEL}"])[0]
    env = dict(os.environ, XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}")
    return subprocess.run(["systemctl", "--user", "restart", UNIT], env=env,
                          capture_output=True, timeout=60).returncode


def recent_log_text():
    cands = [HOME / "Library/Logs/wacli/sync.err.log", HOME / ".wacli/sync-error.log",
             HOME / ".wacli/sync.log", HOME / "Library/Logs/wacli/sync.log"]
    txt = ""
    for p in cands:
        try:
            if p.exists() and NOW - p.stat().st_mtime < 7200:
                with open(p, "rb") as f:
                    f.seek(max(0, p.stat().st_size - 20000))
                    txt += f.read().decode("utf-8", "replace")
        except OSError:
            pass
    if not MAC:
        env = dict(os.environ, XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}")
        try:
            txt += subprocess.run(["journalctl", "--user", "-u", UNIT, "--since", "-65 min",
                                   "-o", "cat", "--no-pager"], env=env, capture_output=True,
                                  text=True, timeout=60).stdout
        except Exception:
            pass
    return txt


def activity_age_min(d):
    st = d.get("store") or {}
    for key in ("last_activity_at", "last_sync_at"):
        v = st.get(key)
        if v:
            try:
                return (NOW - datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()) / 60
            except ValueError:
                pass
    hb = (Path(d.get("store_dir") or HOME / ".wacli")) / "HEARTBEAT"
    if hb.exists():
        return (NOW - hb.stat().st_mtime) / 60
    return None


def upgrade_mac():
    sh(["brew", "trust", "openclaw/tap"], timeout=60)
    rc, out, err = sh(["brew", "upgrade", "openclaw/tap/wacli"], timeout=600)
    sh(["brew", "link", "--overwrite", "wacli"], timeout=60)
    return rc


def weekly_upgrade(st, prev):
    """Proactive upgrade once a week: WhatsApp rejects old clients (405) and the
    server then unlinks the device. Returns True if the binary changed."""
    if (HOME / ".hermes/scripts/wacli_update.py").exists():
        return False  # host has its own dedicated wacli updater job
    if NOW - prev.get("last_upgrade_check", 0) < 7 * 86400:
        st["last_upgrade_check"] = prev.get("last_upgrade_check", 0)
        return False
    st["last_upgrade_check"] = NOW
    before = sh([wacli(), "version"])[1].strip()
    if MAC:
        if not sh(["brew", "list", "--versions", "wacli"])[1].strip():
            return False
        upgrade_mac()
    else:
        import hashlib, io, json as _j, tarfile, urllib.request
        try:
            rel = _j.load(urllib.request.urlopen(
                "https://api.github.com/repos/openclaw/wacli/releases/latest", timeout=30))
            v = rel["tag_name"].lstrip("v")
            if v == before.split()[-1]:
                return False
            arch = {"aarch64": "arm64", "x86_64": "amd64"}.get(platform.machine(), platform.machine())
            asset = f"wacli_{v}_linux_{arch}.tar.gz"
            base = f"https://github.com/openclaw/wacli/releases/download/v{v}/"
            blob = urllib.request.urlopen(base + asset, timeout=120).read()
            sums = urllib.request.urlopen(base + "checksums.txt", timeout=30).read().decode()
            want = [l.split()[0] for l in sums.splitlines() if l.strip().endswith(asset)][0]
            if hashlib.sha256(blob).hexdigest() != want:
                st["actions"].append("upgrade skipped: checksum mismatch")
                return False
            tf = tarfile.open(fileobj=io.BytesIO(blob))
            m = [x for x in tf.getmembers() if os.path.basename(x.name) == "wacli"][0]
            dst = Path(wacli())
            tmp = dst.with_suffix(".new")
            tmp.write_bytes(tf.extractfile(m).read())
            tmp.chmod(0o755)
            tmp.replace(dst)
        except Exception as e:  # noqa: BLE001
            st["actions"].append(f"upgrade check failed: {str(e)[:120]}")
            return False
    after = sh([wacli(), "version"])[1].strip()
    if after != before:
        st["actions"].append(f"upgraded wacli {before} -> {after}")
        return True
    return False


def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    prev = {}
    if STATE.exists():
        try:
            prev = json.loads(STATE.read_text())
        except Exception:
            prev = {}
    st = {"checked_at": datetime.now(timezone.utc).isoformat(), "host": platform.node(),
          "actions": [], "status": "healthy", "problem": None}
    if not wacli():
        st.update(status="not_installed")
        return finish(st, prev, None)
    st["version"] = sh([wacli(), "version"])[1].strip().splitlines()[-1:] or ["?"]
    d = doctor()
    st["doctor"] = {k: d.get(k) for k in ("authenticated", "session_revoked", "connection_state",
                                          "lock_held") if k in d}
    logs = recent_log_text()
    if "authenticated" in d:
        # doctor is authoritative when it answers; old log lines must not
        # keep a freshly re-linked store parked.
        logged_out = (d.get("authenticated") is False or bool(d.get("session_revoked"))
                      or d.get("connection_state") == "logged_out")
    else:
        logged_out = bool(re.search(r'"event"\s*:\s*"logged_out"|not authenticated; run `wacli auth`',
                                    logs[-4000:]))
    if logged_out:
        st.update(status="needs_relink",
                  problem="WhatsApp logged this computer out; owner must re-link it from their phone")
        # Park the sync service so it stops crash-looping while logged out
        # The first tick after the owner
        # re-links sees authenticated + no daemon and starts it again.
        if MAC:
            rc = sh(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"])[0]
        else:
            env = dict(os.environ, XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}")
            rc = subprocess.run(["systemctl", "--user", "stop", UNIT], env=env,
                                capture_output=True, timeout=60).returncode
        if rc == 0:
            st["actions"].append("parked sync service until re-link")
        return finish(st, prev, None)
    if not service_present():
        st.update(status="no_service", problem="wacli is paired but no sync service is installed")
        return finish(st, prev, None)
    if weekly_upgrade(st, prev) and daemon_pid() is not None:
        restart()
        st["actions"].append("restarted sync on new version")
    outdated = re.search(r"(?i)client outdated|\b405\b.*connect failure", logs[-6000:])
    pid = daemon_pid()
    age = activity_age_min(d)
    st["activity_age_min"] = None if age is None else round(age)
    reason = None
    last_up = prev.get("last_upgrade_at", 0)
    if outdated and NOW - last_up < 6 * 3600:
        outdated = None  # already upgraded recently; old 405 lines still in the log tail
    if outdated:
        reason = "WhatsApp rejected this wacli version (405 client outdated)"
        st["last_upgrade_at"] = NOW
        if MAC:
            st["actions"].append(f"brew upgrade rc={upgrade_mac()}")
    elif pid is None:
        reason = "sync daemon not running"
    elif age is not None and age > STALE_MIN and NOW - prev.get("last_stale_restart_at", 0) > 6 * 3600:
        # quiet accounts may not touch HEARTBEAT; cap stale restarts at one per 6h
        reason = f"no WhatsApp activity for {round(age)} min"
        st["last_stale_restart_at"] = NOW
    if reason:
        rc = restart()
        st["actions"].append(f"restart rc={rc} ({reason})")
        time.sleep(40)
        pid2, d2 = daemon_pid(), doctor()
        if d2.get("authenticated") is False or d2.get("session_revoked"):
            # Restarting exposed a server-side logout that an old doctor hid.
            st.update(status="needs_relink",
                      problem="WhatsApp logged this computer out; owner must re-link it from their phone")
        elif pid2 is None:
            st.update(status="restart_failed", problem=f"{reason}; restart did not bring sync back")
        else:
            st.update(status="restarted", problem=None)
    return finish(st, prev, reason)


def finish(st, prev, reason):
    # carry first_seen for the current problem so the notifier can pace follow-ups
    st.setdefault("last_upgrade_at", prev.get("last_upgrade_at", 0))
    st.setdefault("last_upgrade_check", prev.get("last_upgrade_check", 0))
    st.setdefault("last_stale_restart_at", prev.get("last_stale_restart_at", 0))
    st["local_hour"] = time.localtime().tm_hour
    if st["status"] in ("needs_relink", "restart_failed", "no_service"):
        st["problem_since"] = prev.get("problem_since") if prev.get("status") == st["status"] else st["checked_at"]
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1) + "\n")
    tmp.replace(STATE)
    if st["status"] == "restart_failed" and prev.get("status") != "restart_failed":
        print(f"wacli keep-alive on {st['host']}: {st['problem']}. State: {STATE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
