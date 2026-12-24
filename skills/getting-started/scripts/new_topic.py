#!/usr/bin/env python3
"""Make a topic in the owner's group and print its link: new_topic.py "House" """

import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request

HOME = pathlib.Path(os.environ.get("HERMES_HOME") or pathlib.Path.home() / ".hermes")

if len(sys.argv) != 2 or not sys.argv[1].strip():
    raise SystemExit(__doc__)
room = re.search(r"^Room: .*id (-\d+)", (HOME / "onboarding/host.md").read_text(), re.MULTILINE)
token = re.search(r"^TELEGRAM_BOT_TOKEN=(\S+)", (HOME / ".env").read_text(), re.MULTILINE)
if not room or not token:
    raise SystemExit("host.md has no room, or .env has no bot token.")
request = urllib.request.Request(
    f"https://api.telegram.org/bot{token[1]}/createForumTopic",
    data=json.dumps({"chat_id": int(room[1]), "name": sys.argv[1].strip()}).encode(),
    headers={"Content-Type": "application/json"},
)
try:
    with urllib.request.urlopen(request, timeout=30) as response:
        topic = json.load(response)["result"]["message_thread_id"]
except urllib.error.HTTPError as error:
    raise SystemExit(f"Telegram refused it: {json.load(error).get('description')}") from None
except urllib.error.URLError as error:
    raise SystemExit(f"Could not reach Telegram: {error.reason}") from None
print(f"https://t.me/c/{room[1].removeprefix('-100')}/{topic}")
