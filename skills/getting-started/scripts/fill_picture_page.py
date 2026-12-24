#!/usr/bin/env python3
"""Fill in the owner's picture page, so they start from answers instead of a blank form.

    fill_picture_page.py --purpose "..." --vibe "warm, dry, curious" [--colors "..."] [--kind character]

The answers go to an image service. Send design ideas only, never private facts.
Does nothing if the page already has answers or pictures. Never prints the private link.
"""

import argparse
import json
import os
import pathlib
import re
import urllib.error
import urllib.request

HOME = pathlib.Path(os.environ.get("HERMES_HOME") or pathlib.Path.home() / ".hermes")


def call(url, body=None):
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body else None,
        method="PUT" if body else "GET",
        headers={"User-Agent": "Mozilla/5.0 (getting-started)", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise SystemExit(f"The picture page answered {error.code}. The link may have expired.") from None
    except urllib.error.URLError as error:
        raise SystemExit(f"Could not reach the picture page: {error.reason}") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--purpose", required=True)
    parser.add_argument("--vibe", required=True)
    parser.add_argument("--colors", default="")
    parser.add_argument("--kind", default="surprise", choices=["surprise", "character", "symbol"])
    args = parser.parse_args()
    facts = (HOME / "onboarding/host.md").read_text()
    link = re.search(r"^Picture link: (https://\S+)", facts, re.MULTILINE)
    if not link:
        raise SystemExit("There is no picture link for this agent.")
    base = link[1].rstrip("/")
    state = call(base + "/api/state")
    if state["images"] or any(state["brief"].get(key) for key in ("purpose", "vibe", "colors")):
        print("The owner has already started on this page. Left it as it is.")
        return
    name = re.search(r"^# (.+)$", (HOME / "SOUL.md").read_text(), re.MULTILINE)
    answers = {"purpose": args.purpose, "vibe": args.vibe, "colors": args.colors, "kind": args.kind}
    call(base + "/api/brief", {"name": name[1].strip() if name else state["name"], **answers})
    saved = call(base + "/api/state")["brief"]
    if any(saved.get(key) != value for key, value in answers.items()):
        raise SystemExit("The page did not keep the answers. The owner can fill it in by hand.")
    print("Picture page filled in. The owner can change any answer.")


if __name__ == "__main__":
    main()
