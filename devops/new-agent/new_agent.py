#!/usr/bin/env python3
"""Build a Hermes agent for one person from a spec file.

    new_agent.py validate SPEC...
    new_agent.py host SPEC
    new_agent.py build SPEC --overlay DIR
    new_agent.py check SPEC

The overlay is a private directory outside this repo, shared by every agent you build:
    overlay.toml   repo, ref, extras, and the variable names for this agent's own keys:
                   model_key_env (chat) and search_key_env (memory search)
    config.yaml    base Hermes config, without ids or keys
    shared.env     values a spec may ask for by name in services.shared_env
    preamble.md    optional text placed above every SOUL.md
    skills/ plugins/ backup/   copied as they are
"""

from __future__ import annotations

import argparse
import pathlib
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile

import tomllib
import yaml

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spec as specs

REPO_ROOT = HERE.parent.parent
IGNORE = shutil.ignore_patterns("__pycache__", ".git", ".usage.json*", ".curator_*", ".hub", ".archive", ".locks")


def read_env(path: pathlib.Path) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and line[0] != "#")
    return {name.strip(): value.strip().strip("\"'") for name, value in pairs}


def render_config(base: dict, spec: specs.Spec) -> dict:
    owner, operator = str(spec.owner_telegram_id), str(spec.operator_telegram_id)
    config = dict(base)
    config["timezone"] = spec.timezone
    config["browser"] = {**base.get("browser", {}), "cdp_url": f"http://127.0.0.1:{spec.cdp_port}"}
    config["browser"].pop("executable_path", None)
    config["telegram"] = {
        **base.get("telegram", {}),
        "require_mention": True,
        "free_response_chats": f"{owner},{operator}",
        "allowed_chats": "",
        "group_allowed_chats": "",
    }
    home = {"platform": "telegram", "chat_id": owner, "name": f"{spec.owner_name} and {spec.agent_name}"}
    config["platforms"] = {**base.get("platforms", {}), "telegram": {"enabled": True, "home_channel": home}}
    # "Skill patched" and "Redirected current run" mean nothing to a new owner.
    config["display"] = {**base.get("display", {}), "memory_notifications": "off", "busy_ack_enabled": False}
    seen = {"busy_input_prompt": True, "tool_progress_prompt": True}
    config["onboarding"] = {**(base.get("onboarding") or {}), "seen": seen}
    plugins = base.get("plugins", {})
    ours = [folder.name for folder in sorted((HERE / "plugins").iterdir()) if folder.is_dir()]
    config["plugins"] = {**plugins, "enabled": list(dict.fromkeys([*plugins.get("enabled", []), *ours]))}
    return config


def render_env(spec: specs.Spec, settings: dict, shared: dict[str, str]) -> dict[str, str]:
    missing = [name for name in spec.shared_env if name not in shared]
    if missing:
        raise SystemExit(f"shared.env has no value for: {', '.join(missing)}")
    return {
        **{name: shared[name] for name in spec.shared_env},
        **dict.fromkeys(settings["model_key_env"], spec.model_key_file.read_text().strip()),
        **dict.fromkeys(settings["search_key_env"], spec.search_key_file.read_text().strip()),
        "TELEGRAM_BOT_TOKEN": spec.bot_token_file.read_text().strip(),
        "TELEGRAM_ALLOWED_USERS": f"{spec.owner_telegram_id},{spec.operator_telegram_id}",
        "TELEGRAM_HOME_CHANNEL": str(spec.owner_telegram_id),
        "HERMES_GATEWAY_TOKEN": secrets.token_hex(32),
    }


def host_facts(spec: specs.Spec) -> str:
    facts = [
        f"Owner: {spec.owner_name}",
        f"Your name: {spec.agent_name}",
        f"Runs the server: {spec.operator_name}",
        f"Google is ready to connect: {'yes' if spec.google else 'no'}",
    ]
    if spec.avatar_link:
        facts.append(f"Picture link: {spec.avatar_link}")
    return "# This installation\n\n" + "\n".join(facts) + "\n"


def stage(spec: specs.Spec, overlay: pathlib.Path, out: pathlib.Path, restic_password: str) -> None:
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
    soul = (HERE / "SOUL.template.md").read_text().format(**vars(spec))
    (out / "SOUL.md").write_text((preamble.read_text() + "\n" if preamble.exists() else "") + soul)
    (out / "host.md").write_text(host_facts(spec))
    shutil.copy(HERE / "tab_reaper.py", out / "tab_reaper.py")
    shutil.copy(HERE / "agent_setup.sh", out / "agent_setup.sh")
    for kind in ("skills", "plugins", "backup"):
        shutil.copytree(overlay / kind, out / kind, ignore=IGNORE)
    shutil.copytree(HERE / "plugins", out / "plugins", ignore=IGNORE, dirs_exist_ok=True)
    shutil.copytree(REPO_ROOT / "skills/getting-started", out / "skills/getting-started", dirs_exist_ok=True)
    (out / "backup/restic-password").write_text(restic_password)
    conf = spec.backup_env_file.read_text().rstrip() + (
        f'\nAGENT={spec.slug}\nSOURCES="{spec.home}/.hermes /srv/agents/{spec.slug}/profile"\n'
        'EXTRA_EXCLUDES="*/hermes-agent */installs */tools */lsp */audio_cache */image_cache */Cache*"\n'
    )
    (out / "backup/backup.conf").write_text(conf)


def restic_password(spec: specs.Spec) -> str:
    """Kept beside the operator's backup keys: losing the host must not lose the backups."""
    path = spec.backup_env_file.with_name(f"{spec.slug}.restic-password")
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(32))
    return path.read_text().strip()


def ssh(spec: specs.Spec, command: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", spec.host_alias, command],
                          check=False, **kwargs)


def build(spec: specs.Spec, overlay: pathlib.Path) -> int:
    remote = f"/root/new-agent-{spec.slug}"
    with tempfile.TemporaryDirectory() as temporary:
        out = pathlib.Path(temporary)
        stage(spec, overlay, out, restic_password(spec))
        archive = subprocess.run(["tar", "-C", temporary, "-czf", "-", "."], check=True, capture_output=True,
                                 env={"PATH": "/usr/bin:/bin:/usr/local/bin", "COPYFILE_DISABLE": "1"}).stdout
    # Secrets travel on stdin, never in a command line, and the stage is always removed.
    inner = (f"set -e; umask 077; rm -rf {remote}; mkdir {remote}; trap 'rm -rf {remote}' EXIT; "
             f"tar -C {remote} -xzf -; bash {remote}/agent_setup.sh {remote}")
    return ssh(spec, f"sudo -n bash -c {shlex.quote(inner)}", input=archive).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["validate", "host", "build", "check"])
    parser.add_argument("specs", nargs="+")
    parser.add_argument("--overlay", type=pathlib.Path)
    args = parser.parse_args()
    try:
        loaded = [specs.load(path) for path in args.specs]
        specs.check_together(loaded)
    except specs.SpecError as error:
        print(error, file=sys.stderr)
        return 1
    if args.action == "validate":
        print("\n".join(f"{s.agent_name} for {s.owner_name}: ready to build" for s in loaded))
        return 0
    if args.action == "build" and not args.overlay:
        parser.error("build needs --overlay")
    for spec in loaded:
        if args.action == "host":
            command = f"sudo -n bash -s -- {shlex.quote(spec.hostname.split('.')[0])} {shlex.quote(spec.timezone)}"
            code = ssh(spec, command, input=(HERE / "host_setup.sh").read_bytes()).returncode
        elif args.action == "build":
            code = build(spec, args.overlay.expanduser())
        else:
            command = f"sudo -n python3 - {spec.slug} {spec.hostname} {spec.cdp_port} {spec.browser_port}"
            code = ssh(spec, command, input=(HERE / "check.py").read_bytes()).returncode
        if code:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
