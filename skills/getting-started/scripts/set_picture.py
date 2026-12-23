#!/usr/bin/env python3
"""Make the picture the owner chose this bot's Telegram profile photo.

    set_picture.py                 the choice made at the picture link in onboarding/host.md
    set_picture.py picture.jpg     a JPG the owner sent instead

Never prints the bot token or the private picture link.
"""

import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request
import uuid

HOME = pathlib.Path(os.environ.get("HERMES_HOME") or pathlib.Path.home() / ".hermes")
AGENT = {"User-Agent": "Mozilla/5.0 (getting-started)"}


def picture(args):
    if args:
        return pathlib.Path(args[0]).expanduser().read_bytes()
    link = re.search(r"^Picture link: (https://\S+)", (HOME / "onboarding/host.md").read_text(), re.MULTILINE)
    if not link:
        raise SystemExit("There is no picture link for this agent. Ask the owner to send a JPG instead.")
    try:
        with urllib.request.urlopen(
            urllib.request.Request(link[1].rstrip("/") + "/chosen.jpg", headers=AGENT), timeout=30
        ) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise SystemExit("Nothing is chosen yet, or the link has expired. The owner taps 'Use this one'.") from None
        raise SystemExit(f"The picture page answered {error.code}.") from None


def main():
    image = picture(sys.argv[1:])
    if not image.startswith(b"\xff\xd8"):
        raise SystemExit("That is not a JPG. Convert it first.")
    token = re.search(r"^TELEGRAM_BOT_TOKEN=[\"']?([^\"'\s]+)", (HOME / ".env").read_text(), re.MULTILINE)[1]
    edge = uuid.uuid4().hex
    body = (
        f'--{edge}\r\nContent-Disposition: form-data; name="photo"\r\n\r\n'
        f'{json.dumps({"type": "static", "photo": "attach://file"})}\r\n'
        f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="picture.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n"
    ).encode() + image + f"\r\n--{edge}--\r\n".encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/setMyProfilePhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={edge}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            ok = json.load(response).get("ok")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"Telegram refused it: {json.load(error).get('description')}") from None
    except urllib.error.URLError as error:
        raise SystemExit(f"Could not reach Telegram: {error.reason}") from None
    if not ok:
        raise SystemExit("Telegram did not accept the picture.")
    print("Picture set. Telegram apps can take a few minutes to show it.")


if __name__ == "__main__":
    main()
