#!/usr/bin/env python3
"""Check one installed agent on its own host: as root on a server, as the owner on a Mac.

    check.py <slug> <hostname> <cdp-port> <browser-port>

Prints PASS or FAIL per line. Every check exercises the thing itself. Exit 1 if anything failed.
"""

import json
import os
import pathlib
import pwd
import stat
import subprocess
import sys
import tempfile
import urllib.request

SLUG, HOSTNAME, CDP, SCREEN = sys.argv[1:5]
MAC = sys.platform == "darwin"
USER = pwd.getpwuid(os.getuid()) if MAC else pwd.getpwnam(SLUG)
HOME = pathlib.Path(USER.pw_dir)
HH = HOME / ".hermes"
failed = 0
if MAC:
    os.environ["PATH"] = f"{HOME}/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def run(*command, user=None, timeout=120):
    if user and not MAC:
        uid = pwd.getpwnam(user).pw_uid
        command = ("runuser", "-u", user, "--", "env", f"XDG_RUNTIME_DIR=/run/user/{uid}", *command)
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 124, "", "timed out")


def report(name, ok, detail=""):
    global failed
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'' if ok else '  ' + str(detail)[:300]}")


def status(url, *extra):
    return run("curl", "-s", "-o", "/dev/null", "-m", "20", "-w", "%{http_code}", *extra, url).stdout


if MAC:
    unit = run("launchctl", "print", f"gui/{os.getuid()}/ai.hermes.gateway").stdout
    report("gateway is running", "state = running" in unit, unit[:200] or "not loaded")
else:
    unit = run("systemctl", "--user", "show", "hermes-gateway", "-p", "ActiveState,NRestarts,MainPID", user=SLUG).stdout
    report("gateway is running", "ActiveState=active" in unit, unit)
logs = "".join(p.read_text(errors="replace") for p in (HH / "logs").glob("*.log")) if (HH / "logs").is_dir() else ""
report("gateway reached Telegram", "Connected to Telegram" in logs, "no 'Connected to Telegram' in the logs")

token = next(line.split("=", 1)[1].strip() for line in (HH / ".env").read_text().splitlines()
             if line.startswith("TELEGRAM_BOT_TOKEN="))
home = next(line.split("=", 1)[1].strip() for line in (HH / ".env").read_text().splitlines()
            if line.startswith("TELEGRAM_HOME_CHANNEL="))
try:
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getChat?chat_id={home}", timeout=20) as response:
        chat = json.load(response)["result"]
        room, detail = chat["type"] == "private" or chat.get("is_forum") is True, "the room is not a group with topics"
except OSError as error:  # never print the URL, it holds the token
    # Telegram answers 400 for a private chat until the owner first writes to the bot.
    room = not home.startswith("-") and getattr(error, "code", None) == 400
    detail = f"the bot cannot see its room ({type(error).__name__})"
report("owner's group has topics, or is not made yet", room, detail)

# Twice on purpose: a spending limit can accept the first call and refuse everything after it.
for attempt in ("answers a message", "still answers a second one"):
    ask = ("env", f"HOME={HOME}", f"HERMES_HOME={HH}", str(HOME / ".local/bin/hermes"), "-z",
           "Reply with only the word ready.")
    answer = run(*ask, user=SLUG, timeout=240)
    if "Gateway connection failed" in answer.stderr + answer.stdout:
        # A gateway that has just started can be too slow for the first local connection.
        print("NOTE  the gateway was still loading; asking again")
        answer = run(*ask, user=SLUG, timeout=240)
    report(attempt, answer.returncode == 0 and answer.stdout.strip().strip(".").lower() == "ready",
           answer.stdout[-200:] + answer.stderr[-200:])

private = HH if MAC else HOME
report("agent folder is private", stat.S_IMODE(private.stat().st_mode) == 0o700)
report("secrets are private", stat.S_IMODE((HH / ".env").stat().st_mode) == 0o600)

cdp = f"http://127.0.0.1:{CDP}/json/version"
mine = run("curl", "-s", "-m", "10", cdp, user=SLUG)
report("agent can drive its browser", "webSocketDebuggerUrl" in mine.stdout, mine.stdout or mine.stderr)
if MAC:
    # Opening a page is the real test: this Chrome starts with no window.
    page = run("curl", "-s", "-m", "20", "-X", "PUT", f"http://127.0.0.1:{CDP}/json/new?about:blank").stdout
    report("browser opens a page", '"id"' in page, page)
    if '"id"' in page:
        run("curl", "-s", f"http://127.0.0.1:{CDP}/json/close/{json.loads(page)['id']}")
    for name in ("browser", "tabs", "backup"):
        loaded = run("launchctl", "print", f"gui/{os.getuid()}/ai.hermes.agent-{name}").returncode == 0
        report(f"{name} job is set", loaded)
    power = run("pmset", "-g", "custom").stdout.split()
    report("the Mac stays awake", "sleep" in power and power[power.index("sleep") + 1] == "0", " ".join(power))
    if "FileVault is On" in run("fdesetup", "status").stdout:
        print("NOTE  FileVault is on: after a power cut, someone must sign in before the agent is back")
else:
    report("another user cannot read the home folder", run("ls", str(HH), user="nobody").returncode != 0)
    others = {"nobody"} | {p.name for p in pathlib.Path("/srv/agents").iterdir()} - {SLUG}
    for other in sorted(others):
        blocked = run("curl", "-s", "-m", "5", cdp, user=other)
        report(f"{'another agent' if other != 'nobody' else 'another user'} cannot drive it", blocked.returncode != 0)
    screen = run("curl", "-s", "-m", "5", f"http://127.0.0.1:{SCREEN}/", user="nobody")
    report("another user cannot open its screen directly", screen.returncode != 0)

    page = f"https://{HOSTNAME}/{SLUG}/browser/"
    key = pathlib.Path(f"/etc/agents/{SLUG}.browser-key").read_text().strip()
    report("browser page refuses strangers", status(page) == "401", status(page))
    opened = status(page, "-H", f"Cookie: browser_{SLUG}={key}")
    report("browser page opens with the link", opened == "200", opened)

    timers = run("systemctl", "--user", "list-timers", "--all", user=SLUG).stdout
    report("backup and tab timers are set", "agent-backup.timer" in timers and "tab-reaper.timer" in timers, timers)
    report("firewall starts at boot", run("systemctl", "is-enabled", "agents-firewall").stdout.strip() == "enabled")

if (HH / "google").is_dir():
    google = run("env", f"HOME={HOME}", str(HOME / ".local/bin/google-connect"), "--check", user=SLUG)
    report("Google sign-in is ready", google.returncode == 0, google.stdout + google.stderr)

backup = run("bash", str(HH / "backup/hermes-backup.sh"), "archive", user=SLUG, timeout=1800)
state = HH / "backup/status.json"
saved = state.exists() and json.loads(state.read_text()).get("archive_ok") is True
report("backup runs", backup.returncode == 0 and saved, (backup.stdout + backup.stderr)[-300:])
if saved:
    with tempfile.TemporaryDirectory() as target:
        script = (f"set -a; . {HH}/backup/backup.conf; export RESTIC_PASSWORD_FILE={HH}/backup/restic-password; "
                  f"restic -q -r s3:s3.amazonaws.com/$S3_BUCKET/$AGENT restore latest --target {target} "
                  f"--include {HH}/SOUL.md")
        restore = run("bash", "-c", script, timeout=600)
        copy = pathlib.Path(target) / str(HH / "SOUL.md").lstrip("/")
        same = copy.exists() and copy.read_bytes() == (HH / "SOUL.md").read_bytes()
        report("a restored file matches", same, restore.stderr[-300:])

sys.exit(1 if failed else 0)
