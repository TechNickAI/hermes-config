#!/usr/bin/env python3
"""Close browser tabs the agent opened and abandoned.

Hermes opens pages and does not close them, and dozens of idle tabs can exhaust a small
server. A tab is idle when its URL has not changed for IDLE_MIN minutes. Idle tabs close
first, then the longest-idle extras above MAX_PAGES. Sign-ins live in the browser profile,
so closing a tab signs nobody out.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
import urllib.request

CDP = os.environ.get("REAPER_CDP", "http://127.0.0.1:9222")
DB = os.environ.get("REAPER_DB", os.path.expanduser("~/.local/state/tab-reaper.db"))
IDLE_MIN = float(os.environ.get("REAPER_IDLE_MIN", "120"))
CAP_IDLE_MIN = float(os.environ.get("REAPER_CAP_IDLE_MIN", "15"))
MAX_PAGES = int(os.environ.get("REAPER_MAX_PAGES", "8"))
# Closing the last page stops Chromium in this container, and it does not start again.
KEEP_MIN = max(1, int(os.environ.get("REAPER_KEEP_MIN", "1")))
DRY = "--dry-run" in sys.argv


def cdp(path: str, method: str = "GET"):
    req = urllib.request.Request(CDP + path, method=method)
    with urllib.request.urlopen(req, timeout=15) as r:
        body = r.read().decode()
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return body


def close(tid: str) -> None:
    try:
        cdp(f"/json/close/{tid}", "PUT")
    except Exception:  # older Chrome accepts GET only
        cdp(f"/json/close/{tid}")


def main() -> int:
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    db = sqlite3.connect(DB)
    db.execute("CREATE TABLE IF NOT EXISTS tab (id TEXT PRIMARY KEY, url TEXT, changed REAL)")
    now = time.time()
    try:
        pages = [t for t in cdp("/json/list") if t.get("type") == "page"]
    except Exception as e:
        print(f"[reaper] CDP unreachable at {CDP}: {e!r}", file=sys.stderr)
        return 0  # browser down is not this job's failure; liveness is watched elsewhere

    known = {r[0]: (r[1], r[2]) for r in db.execute("SELECT id, url, changed FROM tab")}
    idle: list[tuple[float, dict]] = []
    for p in pages:
        prev = known.get(p["id"])
        if prev is None or prev[0] != p["url"]:
            db.execute("INSERT INTO tab(id,url,changed) VALUES(?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET url=excluded.url, changed=excluded.changed",
                       (p["id"], p["url"], now))
            changed = now
        else:
            changed = prev[1]
        idle.append(((now - changed) / 60, p))
    live = {p["id"] for p in pages}
    db.executemany("DELETE FROM tab WHERE id=?", [(i,) for i in known if i not in live])
    db.commit()

    idle.sort(key=lambda x: -x[0])  # longest idle first
    to_close = [p for m, p in idle if m >= IDLE_MIN]
    remaining = [x for x in idle if x[0] < IDLE_MIN]
    extra = len(remaining) - MAX_PAGES
    for m, p in remaining:
        if extra <= 0:
            break
        if m >= CAP_IDLE_MIN:
            to_close.append(p)
            extra -= 1
    to_close = to_close[: max(0, len(pages) - KEEP_MIN)]

    mins = {p["id"]: m for m, p in idle}
    for p in to_close:
        tag = "DRY " if DRY else ""
        print(f"[reaper] {tag}close idle={mins[p['id']]:.0f}m {p['url'][:120]}")
        if not DRY:
            try:
                close(p["id"])
                db.execute("DELETE FROM tab WHERE id=?", (p["id"],))
            except Exception as e:
                print(f"[reaper] close failed {p['id']}: {e!r}", file=sys.stderr)
    db.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
