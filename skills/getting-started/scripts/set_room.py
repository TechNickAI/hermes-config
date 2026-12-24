#!/usr/bin/env python3
"""Make a Telegram group the main place you and your owner talk.

    $HERMES_HOME/hermes-agent/venv/bin/python scripts/set_room.py [CHAT_ID]

Run it from a conversation in that group and it finds the id itself. Safe to run again.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

from ruamel.yaml import YAML

HOME = pathlib.Path(os.environ.get("HERMES_HOME") or pathlib.Path.home() / ".hermes")


def save(path, text):
    shutil.copy2(path, f"{path}.bak-room-{time.strftime('%Y%m%d%H%M%S')}")
    new = path.with_name(path.name + ".new")
    new.touch(mode=0o600)
    new.write_text(text)
    new.chmod(path.stat().st_mode & 0o777)
    new.replace(path)


def main():
    room = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("HERMES_SESSION_CHAT_ID", "")
    if not re.fullmatch(r"-100\d+", room):
        raise SystemExit("Run this from a conversation in the group, or pass its id. A group gets its final "
                         "id, starting with -100, once topics are turned on.")
    env = (HOME / ".env").read_text()
    token = re.search(r"^TELEGRAM_BOT_TOKEN=[\"']?([^\"'\n]+)", env, re.MULTILINE)[1]
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getChat?chat_id={room}", timeout=20) as reply:
            chat = json.load(reply)["result"]
    except urllib.error.HTTPError as error:
        raise SystemExit(f"Telegram refused it: {json.load(error).get('description')}") from None
    except urllib.error.URLError as error:
        raise SystemExit(f"Could not reach Telegram: {error.reason}") from None
    if not chat.get("is_forum"):
        raise SystemExit("Topics are off. The owner turns them on: open the group, tap its name, Edit, Topics.")

    yaml = YAML()
    yaml.preserve_quotes, yaml.width = True, 4096
    config = yaml.load(HOME / "config.yaml")
    telegram = config["telegram"]
    for key in ("free_response_chats", "group_allowed_chats"):
        chats = [c for c in str(telegram.get(key) or "").split(",") if c]
        telegram[key] = ",".join(dict.fromkeys([room, *chats]))
    home = config["platforms"]["telegram"]["home_channel"]
    old, home["chat_id"], home["name"] = str(home["chat_id"]), room, chat["title"]
    owner = re.search(r"^Owner Telegram id: (\d+)", (HOME / "onboarding/host.md").read_text(), re.MULTILINE)
    if owner:
        telegram.setdefault("channel_overrides", {})[owner[1]] = {
            "system_prompt": "This is the private chat. Do not hold conversations or start work here. Reply in one "
                             "friendly sentence that you talk in your shared group now, with the Room link from "
                             "onboarding/host.md in your Hermes home."}
    with (HOME / "config.yaml.draft").open("w") as draft:
        yaml.dump(config, draft)
    text = (HOME / "config.yaml.draft").read_text()
    (HOME / "config.yaml.draft").unlink()
    save(HOME / "config.yaml", text)

    env = re.sub(r"(?m)^TELEGRAM_HOME_CHANNEL=.*$", f"TELEGRAM_HOME_CHANNEL={room}", env)
    env = re.sub(r"(?m)^TELEGRAM_GROUP_ALLOWED_CHATS=(.*)$",
                 lambda m: "TELEGRAM_GROUP_ALLOWED_CHATS=" + ",".join(
                     dict.fromkeys([room, *(c for c in m[1].split(",") if c)])), env)
    save(HOME / ".env", env)

    facts = [line for line in (HOME / "onboarding/host.md").read_text().splitlines()
             if not line.startswith(("Room:", "Room link:"))]
    facts += [f"Room: a Telegram group with topics, id {room}. This is where you and your owner talk",
              f"Room link: https://t.me/c/{room.removeprefix('-100')}/1"]
    save(HOME / "onboarding/host.md", "\n".join(facts) + "\n")

    saved = HOME / "cron/jobs.json"
    jobs = json.loads(saved.read_text()) if saved.exists() else []
    for job in jobs.get("jobs", []) if isinstance(jobs, dict) else jobs:
        if job.get("deliver") == f"telegram:{old}" and old != room and job["name"] in (
                "skill-librarian", "memory-healthcheck-self"):
            subprocess.run([str(pathlib.Path.home() / ".local/bin/hermes"), "cron", "edit", job["id"], "--deliver",
                            f"telegram:{room}"], check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    print(f"Main room is now {chat['title']} ({room}). Some settings load only at startup: ask your owner to "
          "send /restart here once you have finished replying.")


if __name__ == "__main__":
    main()
