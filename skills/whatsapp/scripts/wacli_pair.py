#!/usr/bin/env python3
"""Re-link WhatsApp (wacli) with a phone-number pairing code. No QR, no screen needed.

Usage:  python3 wacli_pair.py +15551234567
        python3 wacli_pair.py --status

Prints the 8-character pairing code (within ~60s) and exits. A detached worker
keeps the pairing open; once the owner types the code into WhatsApp on their
phone (Settings > Linked devices > Link a device > Link with phone number
instead), it finishes the first sync and restarts the background sync service.

Codes expire after a few minutes. If it lapses, run this again for a new one.
State/log: ~/.hermes/jobstate/wacli/pair.json, pair.log
"""
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
os.environ["PATH"] = ":".join([str(HOME / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin",
                               "/usr/bin", "/bin", "/usr/sbin", "/sbin", os.environ.get("PATH", "")])
os.environ.pop("WACLI_READONLY", None)
MAC = platform.system() == "Darwin"
SD = HOME / ".hermes/jobstate/wacli"
PAIR = SD / "pair.json"
LOG = SD / "pair.log"
LABEL, UNIT = "com.wacli.sync", "wacli-sync.service"
W = shutil.which("wacli")
SENV = dict(os.environ, XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}")


def write(d):
    SD.mkdir(parents=True, exist_ok=True)
    tmp = PAIR.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1) + "\n")
    tmp.replace(PAIR)


def svc(action):
    if MAC:
        uid, plist = os.getuid(), HOME / "Library/LaunchAgents" / f"{LABEL}.plist"
        if action == "stop":
            subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True)
        elif plist.exists():
            subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist)], capture_output=True)
            subprocess.run(["launchctl", "kickstart", "-k", f"gui/{uid}/{LABEL}"], capture_output=True)
    else:
        subprocess.run(["systemctl", "--user", "restart" if action == "start" else "stop", UNIT],
                       env=SENV, capture_output=True)


def store_dir():
    try:
        d = json.loads(subprocess.run([W, "--json", "--read-only", "doctor"], capture_output=True,
                                      text=True, timeout=30).stdout)
        return Path((d.get("data") or d).get("store_dir"))
    except Exception:
        return HOME / (".local/state/wacli" if not MAC else ".wacli")


def status():
    d = json.loads(subprocess.run([W, "--json", "--read-only", "doctor"], capture_output=True,
                                  text=True, timeout=30).stdout or "{}")
    d = d.get("data") or d
    p = json.loads(PAIR.read_text()) if PAIR.exists() else {}
    print(json.dumps({"authenticated": d.get("authenticated"), "connection_state": d.get("connection_state"),
                      "pairing": p.get("state"), "pairing_updated": p.get("updated_at")}, indent=1))


def worker(phone):
    """Detached: logout stale session, pair by phone, then hand back to the sync service."""
    st = {"phone_suffix": phone[-4:], "state": "starting", "started_at": time.time()}
    write(st)
    svc("stop")
    time.sleep(3)
    sd = store_dir()
    bdir = HOME / ".hermes/backups/wacli" / (datetime.now().strftime("%Y%m%dT%H%M%S") + "-prepair")
    bdir.mkdir(parents=True, exist_ok=True)
    for name in ("session.db", "wacli.db"):
        if (sd / name).exists():
            with sqlite3.connect(f"file:{sd / name}?mode=ro", uri=True) as s, sqlite3.connect(bdir / name) as t:
                s.backup(t)
    with open(LOG, "a") as log:
        subprocess.run([W, "auth", "logout"], stdout=log, stderr=log, timeout=120)
        p = subprocess.Popen([W, "--events", "auth", "--phone", phone, "--idle-exit", "60s"],
                             stdout=log, stderr=subprocess.PIPE, text=True)
        for line in p.stderr:
            log.write(line)
            log.flush()
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            kind = ev.get("event")
            if kind == "pair_code":
                st.update(state="code_ready", code=ev["data"]["code"], updated_at=time.time())
            elif kind in ("paired", "pair_success", "connected", "authenticated"):
                st.update(state="paired", updated_at=time.time())
            elif kind in ("error", "pair_error", "logged_out"):
                st.update(state="error", error=str(ev.get("data"))[:300], updated_at=time.time())
            write(st)
        rc = p.wait()
    ok = json.loads(subprocess.run([W, "--json", "--read-only", "doctor"], capture_output=True,
                                   text=True, timeout=30).stdout or "{}").get("data", {}).get("authenticated")
    st.update(state="done" if ok else "failed", rc=rc, updated_at=time.time())
    st.pop("code", None)
    write(st)
    svc("start")


def main():
    if not W:
        sys.exit("wacli is not installed on this computer")
    if len(sys.argv) > 1 and sys.argv[1] == "--status":
        return status()
    if len(sys.argv) > 2 and sys.argv[1] == "--worker":
        return worker(sys.argv[2])
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    phone = re.sub(r"\D", "", sys.argv[1])
    if len(phone) < 8:
        sys.exit("Give the full phone number with country code, e.g. +15551234567")
    SD.mkdir(parents=True, exist_ok=True)
    running = False
    if PAIR.exists():
        prev = json.loads(PAIR.read_text())
        if prev.get("state") in ("starting", "code_ready") and time.time() - prev.get("started_at", 0) < 240:
            if prev.get("phone_suffix") != phone[-4:]:
                sys.exit("A code for a different number is still pending. Wait 4 minutes, then run this again.")
            if prev.get("code"):
                print(f"Pairing code (still valid): {prev['code']}")
                return
            running = True  # still starting: wait for it instead of launching a second one
    if not running:
        subprocess.Popen([sys.executable, __file__, "--worker", phone], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(90):
        time.sleep(1)
        try:
            d = json.loads(PAIR.read_text())
        except Exception:
            continue
        if d.get("state") == "code_ready" and time.time() - d.get("started_at", 0) < 120:
            print(f"Pairing code: {d['code']}")
            print("On the phone: WhatsApp > Settings > Linked devices > Link a device > "
                  "'Link with phone number instead', then type this code. It expires in a few minutes.")
            return
        if d.get("state") in ("error", "failed"):
            sys.exit(f"Pairing failed: {d.get('error', d.get('state'))}. See {LOG}")
    sys.exit(f"No pairing code after 90s. See {LOG}")


if __name__ == "__main__":
    main()
