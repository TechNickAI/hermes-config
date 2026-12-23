#!/usr/bin/env python3
"""Connect the owner's Google account through the browser they share with the agent.

    google-connect you@example.com [--readonly] [--services gmail,calendar,...]
    google-connect --check

Opens Google's page in the shared browser, waits up to an hour for the owner to approve,
then reads from each service to prove it works. It prints no links, codes or contents.

gog waits for the approval on 127.0.0.1. On a server the browser runs in a container, where
that address leads nowhere, so this script passes the finished address on to gog itself.
Runs on the Python 3.9 that Apple ships.
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

CDP = os.environ.get("GOOGLE_CDP", "http://127.0.0.1:9222")
GOG = os.environ.get("GOOGLE_GOG", "gog")
SERVICES = "gmail,calendar,drive,docs,sheets,slides,contacts,tasks,people"
WAIT_MINUTES = 60
PROBES = {
    "gmail": ("gmail", "search", "newer_than:30d", "--max", "1"),
    "calendar": ("calendar", "calendars", "--max", "1"),
    "drive": ("drive", "ls", "--max", "1"),
    "contacts": ("contacts", "list", "--max", "1"),
    "tasks": ("tasks", "lists", "list", "--max", "1"),
}
DONE_PAGE = "data:text/html," + urllib.parse.quote(
    "<title>Finished</title><body style='font:24px sans-serif;margin:15% auto;max-width:20em'>"
    "Finished here. Your agent will tell you in the chat whether it worked.")


def tabs(path, method="GET"):
    with urllib.request.urlopen(urllib.request.Request(CDP + path, method=method), timeout=15) as reply:
        return json.loads(reply.read() or b"null")


def open_tab(url):
    return tabs("/json/new?" + urllib.parse.quote(url, safe=""), "PUT")


def start_gog(email, services, readonly, folder):
    """Start gog's own listener. Return the process and the sign-in link it printed."""
    # gog also opens the link in the machine's default browser, which is the wrong one here.
    for name in ("open", "xdg-open"):
        quiet = folder / name
        quiet.write_text("#!/bin/sh\nexit 0\n")
        quiet.chmod(0o755)
    log = folder / "log"
    command = [GOG, "auth", "add", email, "--services", services, "--force-consent", "--timeout", f"{WAIT_MINUTES}m"]
    if readonly:
        command.append("--readonly")
    with log.open("w") as out:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                   env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}"})
    for _ in range(60):
        link = re.search(r"https://accounts\.google\.com/\S+", log.read_text())
        if link:
            return process, link[0], log
        if process.poll() is not None:
            break
        time.sleep(0.5)
    process.kill()
    raise SystemExit("gog did not start: " + clean(log.read_text()))


def clean(text):
    """What gog said, without the link or any code."""
    return re.sub(r"https?://\S+", "<link>", text).strip()[-400:]


def finished_tabs(callback):
    return [tab for tab in tabs("/json/list") if tab.get("url", "").startswith(callback + "?")]


def pass_on(callback):
    """Give gog the finished address, in case the browser could not reach it."""
    for tab in finished_tabs(callback):
        try:
            urllib.request.urlopen(tab["url"], timeout=10).close()
        except (OSError, urllib.error.HTTPError):
            pass  # gog already has it and has stopped listening; its exit code decides


def check():
    """Would Google show its sign-in page? Catches a deleted or mistyped client."""
    with tempfile.TemporaryDirectory() as folder:
        process, link, _ = start_gog("check@example.com", "gmail,calendar", False, pathlib.Path(folder))
        process.kill()
        process.wait()
    request = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        landed = urllib.parse.urlsplit(reply.url).path
    if "error" in landed or "/signin/" not in landed:
        raise SystemExit(f"Google refused the sign-in link ({landed})")
    tabs("/json/version")
    print("Google sign-in is ready")


def connect(email, services, readonly):
    with tempfile.TemporaryDirectory() as folder:
        process, link, log = start_gog(email, services, readonly, pathlib.Path(folder))
        try:
            callback = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)["redirect_uri"][0]
            open_tab(link + "&login_hint=" + urllib.parse.quote(email))
            print("The Google page is open in the shared browser. Waiting for the owner.", flush=True)
            while process.poll() is None:
                try:
                    pass_on(callback)
                except OSError:
                    pass  # the browser is restarting; gog is still waiting
                time.sleep(2)
        finally:
            if process.poll() is None:
                process.kill()
        used = finished_tabs(callback)  # their address holds the code, so do not leave them open
        if used:
            open_tab(DONE_PAGE)
            for tab in used:
                urllib.request.urlopen(f"{CDP}/json/close/{tab['id']}", timeout=15).close()
        said = log.read_text()
    if process.returncode:
        if "access_denied" in said:
            raise SystemExit("NOT CONNECTED: the owner pressed Cancel.")
        if "deadline exceeded" in said or "canceled" in said:
            raise SystemExit("NOT CONNECTED: nobody finished within an hour. Run it again when they are ready.")
        raise SystemExit("NOT CONNECTED: " + clean(said))
    missing = []
    for service, probe in PROBES.items():
        if service in services.split(","):
            works = subprocess.run([GOG, *probe, "-a", email], stdin=subprocess.DEVNULL, capture_output=True,
                                   timeout=90, check=False).returncode == 0
            print(f"{service}: {'works' if works else 'NO ACCESS'}")
            if not works:
                missing.append(service)
    if missing:
        raise SystemExit(f"PARTLY CONNECTED: no access to {', '.join(missing)}. They may have left a box unticked. "
                         "Run it again and ask them to tick every box they are happy with.")
    print("CONNECTED")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email", nargs="?")
    parser.add_argument("--services", default=SERVICES)
    parser.add_argument("--readonly", action="store_true", help="ask Google for reading only")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        check()
    elif args.email and "@" in args.email and not args.email.startswith("-"):
        connect(args.email, args.services, args.readonly)
    else:
        parser.error("give the Google address to connect")


if __name__ == "__main__":
    sys.exit(main())
