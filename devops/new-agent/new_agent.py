#!/usr/bin/env python3
"""Build a Hermes agent for one person from their settings file.

    new_agent.py host PERSON.toml
    new_agent.py build PERSON.toml --overlay DIR
    new_agent.py check PERSON.toml

The overlay is a private directory outside this repo, shared by every agent you build:
    overlay.toml   repo, ref, extras, and the variable names for this agent's own keys:
                   model_key_env (chat) and search_key_env (memory search)
    config.yaml    base Hermes config, without ids or keys
    shared.env     values a spec may ask for by name in services.shared_env
    preamble.md    optional text placed above every SOUL.md
    google-client.json   Google OAuth client, needed only when a spec sets google = true
    skills/ plugins/ backup/   copied as they are
"""

from __future__ import annotations

import argparse
import json
import pathlib
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import types

import tomllib
import yaml

HERE = pathlib.Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
SCRIPTS = {"linux": ("host_setup.sh", "agent_setup.sh"), "mac": ("mac_host_setup.sh", "mac_agent_setup.sh")}
IGNORE = shutil.ignore_patterns("__pycache__", ".git", ".usage.json*", ".curator_*", ".hub", ".archive", ".locks")


def load(path: str | pathlib.Path) -> types.SimpleNamespace:
    """The person's settings, flattened. Files are named relative to the settings file."""
    path = pathlib.Path(path).expanduser()
    data = tomllib.loads(path.read_text())
    owner, agent, host, operator = (data[name] for name in ("owner", "agent", "host", "operator"))
    services, slot = data.get("services", {}), host.get("slot", 0)
    files = {key: path.parent / pathlib.Path(agent[key]).expanduser()
             for key in ("bot_token_file", "model_key_file", "search_key_file", "backup_env_file")}
    return types.SimpleNamespace(
        **files,
        slug=agent["slug"], agent_name=agent["name"], agent_role=agent["role"],
        owner_name=owner["name"], owner_telegram_id=owner["telegram_id"], timezone=owner["timezone"],
        operator_name=operator["name"], operator_telegram_id=operator["telegram_id"],
        room=owner.get("room", 0), support_group=operator.get("support_group", 0), support_bots=operator.get("support_bots", []),
        kind=host.get("kind", "linux"), host_alias=host["ssh_alias"], hostname=host.get("hostname", ""),
        # Each agent on a server gets its own ports and network.
        cdp_port=21000 + slot * 10, browser_port=21001 + slot * 10, subnet=f"172.30.{slot}.0/24",
        home=f"/home/{agent['slug']}",
        shared_env=services.get("shared_env", []), google=services.get("google", False),
        whatsapp=services.get("whatsapp", True),
        avatar_link=services.get("avatar_link", ""),
    )


def read_env(path: pathlib.Path) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and line[0] != "#")
    return {name.strip(): value.strip().strip("\"'") for name, value in pairs}


def render_config(base: dict, spec) -> dict:
    owner, operator = str(spec.owner_telegram_id), str(spec.operator_telegram_id)
    room = str(spec.room or owner)  # until the owner makes a group, home is their private chat
    groups = ",".join(str(chat) for chat in (spec.room, spec.support_group) if chat)
    config = dict(base)
    config["timezone"] = spec.timezone
    config["browser"] = {**base.get("browser", {}), "cdp_url": f"http://127.0.0.1:{spec.cdp_port}"}
    config["browser"].pop("executable_path", None)
    config["telegram"] = {
        **base.get("telegram", {}),
        # The owner can add the agent to any group and it answers them there without a tag.
        # In a group not listed here, only the people in TELEGRAM_ALLOWED_USERS get an answer.
        "require_mention": False,
        "free_response_chats": ",".join(dict.fromkeys([room, owner, operator])),
        "allowed_chats": "",
        "group_allowed_chats": groups,
        "channel_overrides": {
            **base.get("telegram", {}).get("channel_overrides", {}),
            # Everyday conversation belongs in the room, where each subject has its own topic.
            **({} if not spec.room else {owner: {"system_prompt": f"This is the private chat, not {spec.owner_name}'s room. Do not hold "
                                     "conversations or start work here. Reply in one friendly sentence that you "
                                     "talk in your shared group now, with the Room link from "
                                     "onboarding/host.md in your Hermes home."}}),
        },
    }
    home = {"platform": "telegram", "chat_id": room, "name": f"{spec.owner_name} and {spec.agent_name}"}
    config["platforms"] = {**base.get("platforms", {}), "telegram": {"enabled": True, "home_channel": home}}
    seen = {"busy_input_prompt": True, "tool_progress_prompt": True}
    config["onboarding"] = {**(base.get("onboarding") or {}), "seen": seen}
    plugins = base.get("plugins", {})
    ours = [folder.name for folder in sorted((HERE / "plugins").iterdir()) if folder.is_dir()]
    config["plugins"] = {**plugins, "enabled": list(dict.fromkeys([*plugins.get("enabled", []), *ours]))}
    return config


def render_env(spec, settings: dict, shared: dict[str, str]) -> dict[str, str]:
    missing = [name for name in spec.shared_env if name not in shared]
    if missing:
        raise SystemExit(f"shared.env has no value for: {', '.join(missing)}")
    users = (spec.owner_telegram_id, spec.operator_telegram_id, *spec.support_bots)
    groups = ",".join(str(chat) for chat in (spec.room, spec.support_group) if chat)
    return {
        "TELEGRAM_GROUP_ALLOWED_CHATS": groups,
        **{name: shared[name] for name in spec.shared_env},
        **dict.fromkeys(settings["model_key_env"], spec.model_key_file.read_text().strip()),
        **dict.fromkeys(settings["search_key_env"], spec.search_key_file.read_text().strip()),
        "TELEGRAM_BOT_TOKEN": spec.bot_token_file.read_text().strip(),
        "TELEGRAM_ALLOWED_USERS": ",".join(map(str, users)),
        "TELEGRAM_HOME_CHANNEL": str(spec.room or spec.owner_telegram_id),
        "HERMES_GATEWAY_TOKEN": secrets.token_hex(32),
    }


def host_facts(spec) -> str:
    owner, operator = spec.owner_name, spec.operator_name
    if spec.kind == "mac":
        where = [
            f"Runs on: {owner}'s own Mac, in {owner}'s account, so you can reach the files on it",
            f"Helps with technical problems: {operator}",
            f"Who can see what: this runs on {owner}'s Mac. {operator} keeps the backups, which include "
            "these chats, and could technically read them",
            "Shared browser: a separate Chrome on this Mac. Open a page and its window appears on the "
            "Mac's screen, where the owner signs in",
            "Permissions: the first time you open Desktop, Documents or Downloads, macOS asks on the "
            "Mac's screen, and calls you \"osascript\". Tell the owner that name before you do it, and "
            "that you wait until they answer. An unanswered question can count as a no, and macOS does not ask "
            "again: the fix is System Settings, Privacy & Security, Files & Folders, osascript",
        ]
    else:
        where = [
            f"Runs the server: {operator}",
            f"Who can see what: {operator} runs the server and could technically see everything on it, "
            "including these chats",
        ]
    facts = [
        f"Owner: {owner}",
        f"Your name: {spec.agent_name}",
        f"Owner Telegram id: {spec.owner_telegram_id}",
        *([f"Room: a Telegram group with topics, id {spec.room}. This is where you and {owner} talk",
           f"Room link: https://t.me/c/{str(spec.room).removeprefix('-100')}/1"] if spec.room else []),
        *where,
        f"Google is ready to connect: {'yes' if spec.google else 'no'}",
        f"WhatsApp is ready to connect: {'yes' if spec.whatsapp else 'no'}",
    ]
    if spec.avatar_link:
        facts.append(f"Picture link: {spec.avatar_link}")
    return "# This installation\n\n" + "\n".join(facts) + "\n"


def stage(spec, overlay: pathlib.Path, out: pathlib.Path, restic_password: str) -> None:
    settings = tomllib.loads((overlay / "overlay.toml").read_text())
    build = {
        "SLUG": spec.slug, "HOSTNAME": spec.hostname, "ZONE": spec.timezone,
        "CDP_PORT": spec.cdp_port, "BROWSER_PORT": spec.browser_port, "SUBNET": spec.subnet,
        "REPO": settings["repo"], "REF": settings["ref"], "EXTRAS": settings["extras"],
    }
    (out / "build.env").write_text("".join(f"{k}={shlex.quote(str(v))}\n" for k, v in build.items()))
    base = yaml.safe_load((overlay / "config.yaml").read_text())
    (out / "config.yaml").write_text(yaml.safe_dump(render_config(base, spec), sort_keys=False, allow_unicode=True))
    env = render_env(spec, settings, read_env(overlay / "shared.env"))
    (out / "hermes.env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    preamble = overlay / "preamble.md"
    soul = (HERE / "SOUL.template.md").read_text().format(**vars(spec), place="Mac" if spec.kind == "mac" else "server")
    (out / "SOUL.md").write_text((preamble.read_text() + "\n" if preamble.exists() else "") + soul)
    (out / "host.md").write_text(host_facts(spec))
    shutil.copy(HERE / "tab_reaper.py", out / "tab_reaper.py")
    shutil.copy(HERE / SCRIPTS[spec.kind][1], out / "agent_setup.sh")
    for kind in ("skills", "plugins", "backup"):
        shutil.copytree(overlay / kind, out / kind, ignore=IGNORE)
    if (overlay / "housekeeping").is_dir():
        shutil.copytree(overlay / "housekeeping", out / "housekeeping", ignore=shutil.ignore_patterns("*.bak-*"))
        shutil.copy(HERE / "housekeeping.py", out / "housekeeping/housekeeping.py")
        who = {"owner": spec.owner_name, "room": spec.room or spec.owner_telegram_id, "operator": spec.operator_telegram_id}
        (out / "housekeeping/who.json").write_text(json.dumps(who))
    shutil.copytree(HERE / "plugins", out / "plugins", ignore=IGNORE, dirs_exist_ok=True)
    shutil.copytree(REPO_ROOT / "skills/getting-started", out / "skills/getting-started", dirs_exist_ok=True)
    if spec.whatsapp:
        shutil.copy(HERE / "whatsapp_setup.sh", out / "whatsapp_setup.sh")
        (out / "whatsapp_alerts").write_text(f"telegram:{spec.operator_telegram_id}")
        shutil.copytree(REPO_ROOT / "skills/whatsapp", out / "skills/whatsapp", ignore=IGNORE, dirs_exist_ok=True)
    if spec.google:
        client = overlay / "google-client.json"
        if not client.is_file():
            raise SystemExit(f"services.google is true but {client} does not exist")
        shutil.copytree(HERE / "google", out / "google", ignore=IGNORE)
        shutil.copy(client, out / "google/client.json")
        shutil.copytree(REPO_ROOT / "skills/gog", out / "skills/gog", dirs_exist_ok=True)
    (out / "backup/restic-password").write_text(restic_password)
    # The backup script sources this file on the Mac, where $HOME becomes the owner's home.
    sources = "$HOME/.hermes" if spec.kind == "mac" else f"{spec.home}/.hermes /srv/agents/{spec.slug}/profile"
    conf = spec.backup_env_file.read_text().rstrip() + (
        f'\nAGENT={spec.slug}\nSOURCES="{sources}"\n'
        'EXTRA_EXCLUDES="*/hermes-agent */installs */tools */lsp */audio_cache */image_cache */Cache*"\n'
    )
    (out / "backup/backup.conf").write_text(conf)


def restic_password(spec) -> str:
    """Kept beside the operator's backup keys: losing the host must not lose the backups."""
    path = spec.backup_env_file.with_name(f"{spec.slug}.restic-password")
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(32))
    return path.read_text().strip()


def ssh(spec, command: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", spec.host_alias, command],
                          check=False, **kwargs)


def build(spec, overlay: pathlib.Path) -> int:
    mac = spec.kind == "mac"
    remote = f"{'.' if mac else '/root/'}new-agent-{spec.slug}"  # on a Mac, inside the owner's home
    with tempfile.TemporaryDirectory() as temporary:
        out = pathlib.Path(temporary)
        stage(spec, overlay, out, restic_password(spec))
        archive = subprocess.run(["tar", "-C", temporary, "-czf", "-", "."], check=True, capture_output=True,
                                 env={"PATH": "/usr/bin:/bin:/usr/local/bin", "COPYFILE_DISABLE": "1"}).stdout
    # Secrets travel on stdin, never in a command line, and the stage is always removed.
    inner = (f"set -e; umask 077; rm -rf {remote}; mkdir {remote}; trap 'rm -rf {remote}' EXIT; "
             f"tar -C {remote} -xzf -; bash {remote}/agent_setup.sh {remote}")
    return ssh(spec, f"{'' if mac else 'sudo -n '}bash -c {shlex.quote(inner)}", input=archive).returncode


def prepare_host(spec) -> int:
    script = (HERE / SCRIPTS[spec.kind][0]).read_bytes()
    if spec.kind == "linux":
        command = f"sudo -n bash -s -- {shlex.quote(spec.hostname.split('.')[0])} {shlex.quote(spec.timezone)}"
        return ssh(spec, command, input=script).returncode
    # The owner types their Mac password, so the script cannot also arrive on stdin.
    copied = ssh(spec, "umask 077; cat > .new-agent-host.sh", input=script)
    if copied.returncode:
        return copied.returncode
    terminal = ["-t"] if sys.stdin.isatty() else []
    run = "bash .new-agent-host.sh; code=$?; rm -f .new-agent-host.sh; exit $code"
    return subprocess.run(["ssh", *terminal, spec.host_alias, run], check=False).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["host", "build", "check"])
    parser.add_argument("settings", nargs="+")
    parser.add_argument("--overlay", type=pathlib.Path)
    args = parser.parse_args()
    if args.action == "build" and not args.overlay:
        parser.error("build needs --overlay")
    for spec in map(load, args.settings):
        if args.action == "host":
            code = prepare_host(spec)
        elif args.action == "build":
            code = build(spec, args.overlay.expanduser())
        else:
            root = "" if spec.kind == "mac" else "sudo -n "
            command = f"{root}python3 - {spec.slug} {spec.hostname or '-'} {spec.cdp_port} {spec.browser_port}"
            code = ssh(spec, command, input=(HERE / "check.py").read_bytes()).returncode
        if code:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
