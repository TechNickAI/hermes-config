"""The per-person spec: one TOML file that says everything a build needs to know.

The spec holds decisions, never secrets. A secret is named by the path of a 0600 file on
the operator's machine. ``load`` reports every problem at once, so one pass fixes them.
"""

from __future__ import annotations

import pathlib
import re
import stat
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import tomllib

SLUG = re.compile(r"^[a-z][a-z0-9-]{1,20}$")
HOSTNAME = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")
LOOKS_SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{12,}|\b\d{8,10}:[A-Za-z0-9_-]{30,}|AKIA[A-Z0-9]{12,})")
RESERVED_USERS = {"root", "ubuntu", "admin", "caddy", "docker", "nobody", "daemon"}
PORTS_PER_AGENT = 10
FIRST_PORT = 21000


class SpecError(ValueError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(f"- {problem}" for problem in problems))


@dataclass(frozen=True)
class Spec:
    slug: str  # Linux user, backup name and URL path
    owner_name: str
    owner_telegram_id: int
    timezone: str
    agent_name: str
    agent_role: str
    host_alias: str
    hostname: str
    slot: int  # position on a shared host; decides the ports
    bot_token_file: pathlib.Path
    model_key_file: pathlib.Path
    search_key_file: pathlib.Path  # memory search only; some routers cannot meter it against a limit
    backup_env_file: pathlib.Path  # S3 bucket and keys limited to this agent's folder
    daily_limit_usd: float
    operator_name: str
    operator_telegram_id: int
    shared_env: tuple[str, ...] = ()
    google: bool = False
    kind: str = "linux"  # or "mac": the owner's own Mac, in their own account
    avatar_link: str = ""
    support_group: int = 0  # Telegram group shared by owner, operator and agent; 0 for none
    support_bots: tuple[int, ...] = ()  # other agents in that group that may call on this one

    def port(self, offset: int) -> int:
        return FIRST_PORT + self.slot * PORTS_PER_AGENT + offset

    @property
    def cdp_port(self) -> int:
        return self.port(0)

    @property
    def browser_port(self) -> int:
        return self.port(1)

    @property
    def dashboard_port(self) -> int:
        return self.port(2)

    @property
    def subnet(self) -> str:
        return f"172.30.{self.slot}.0/24"

    @property
    def home(self) -> str:
        return f"/home/{self.slug}"

    @property
    def browser_url(self) -> str:
        return f"https://{self.hostname}/{self.slug}/browser/"


def _secret_file(raw: object, field: str, base: pathlib.Path, problems: list[str]) -> pathlib.Path:
    if not isinstance(raw, str) or not raw:
        problems.append(f"{field}: give the path of a file holding the secret")
        return pathlib.Path()
    path = pathlib.Path(raw).expanduser()
    path = path if path.is_absolute() else base / path
    if not path.is_file():
        problems.append(f"{field}: {path} does not exist")
    elif not path.read_text().strip():
        problems.append(f"{field}: {path} is empty")
    elif stat.S_IMODE(path.stat().st_mode) & 0o077:
        problems.append(f"{field}: {path} is readable by others; run chmod 600 on it")
    return path


def _telegram_id(raw: object, field: str, problems: list[str]) -> int:
    # bool is an int in Python, and a negative id is a group.
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        problems.append(f"{field}: must be the person's numeric Telegram id, not an @handle or a group")
        return 0
    return raw


def load(path: str | pathlib.Path) -> Spec:
    path = pathlib.Path(path).expanduser()
    text = path.read_text()
    problems: list[str] = []
    if LOOKS_SECRET.search(text):
        problems.append("the spec contains something that looks like a key or token; move it to a file")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise SpecError([*problems, f"not valid TOML: {error}"]) from error

    def section(name: str) -> dict:
        value = data.get(name)
        if not isinstance(value, dict):
            problems.append(f"[{name}] section is missing")
            return {}
        return value

    owner, agent, host, operator = (section(n) for n in ("owner", "agent", "host", "operator"))
    services = data.get("services", {})

    def text_field(table: dict, key: str, label: str) -> str:
        value = table.get(key)
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{label}: required")
            return ""
        if "\n" in value:
            problems.append(f"{label}: keep it to one line")
        return value.strip()

    slug = text_field(agent, "slug", "agent.slug")
    if slug and (not SLUG.match(slug) or slug in RESERVED_USERS):
        problems.append("agent.slug: 2 to 21 lowercase letters, digits or dashes, and not a system user")
    zone = text_field(owner, "timezone", "owner.timezone")
    if zone:
        try:
            ZoneInfo(zone)
        except (KeyError, ValueError, OSError):  # ZoneInfoNotFoundError is a KeyError
            problems.append(f"owner.timezone: {zone!r} is not a timezone name like America/Chicago")
    kind = host.get("kind", "linux")
    if kind not in ("linux", "mac"):
        problems.append('host.kind: "linux" or "mac"')
    # Only a server has a web address. On a Mac the browser is a window in front of its owner.
    hostname = "" if kind == "mac" else text_field(host, "hostname", "host.hostname")
    if hostname and not HOSTNAME.match(hostname):
        problems.append(f"host.hostname: {hostname!r} is not a full lowercase domain name")
    slot = host.get("slot", 0)
    if isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot <= 9:
        problems.append("host.slot: a number from 0 to 9, different for each agent on the host")
        slot = 0
    limit = agent.get("daily_limit_usd")
    if isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit <= 0:
        problems.append("agent.daily_limit_usd: required, above zero")
        limit = 0
    shared = services.get("shared_env", [])
    if not isinstance(shared, list) or not all(re.fullmatch(r"[A-Z][A-Z0-9_]*", str(n)) for n in shared):
        problems.append("services.shared_env: a list of variable NAMES to copy from the operator's env file")
        shared = []

    support_group = operator.get("support_group", 0)
    if isinstance(support_group, bool) or not isinstance(support_group, int) or support_group > 0:
        problems.append("operator.support_group: a group id, which is a negative number")
    support_bots = operator.get("support_bots", [])
    if not isinstance(support_bots, list):
        problems.append("operator.support_bots: a list of numeric bot ids")
        support_bots = []
    support_bots = [_telegram_id(bot, "operator.support_bots", problems) for bot in support_bots]

    spec = Spec(
        slug=slug,
        owner_name=text_field(owner, "name", "owner.name"),
        owner_telegram_id=_telegram_id(owner.get("telegram_id"), "owner.telegram_id", problems),
        timezone=zone,
        agent_name=text_field(agent, "name", "agent.name"),
        agent_role=text_field(agent, "role", "agent.role"),
        host_alias=text_field(host, "ssh_alias", "host.ssh_alias"),
        hostname=hostname,
        slot=slot,
        bot_token_file=_secret_file(agent.get("bot_token_file"), "agent.bot_token_file", path.parent, problems),
        model_key_file=_secret_file(agent.get("model_key_file"), "agent.model_key_file", path.parent, problems),
        search_key_file=_secret_file(agent.get("search_key_file"), "agent.search_key_file", path.parent, problems),
        backup_env_file=_secret_file(agent.get("backup_env_file"), "agent.backup_env_file", path.parent, problems),
        daily_limit_usd=float(limit),
        operator_name=text_field(operator, "name", "operator.name"),
        operator_telegram_id=_telegram_id(operator.get("telegram_id"), "operator.telegram_id", problems),
        kind=kind,
        shared_env=tuple(shared),
        google=bool(services.get("google", False)),
        avatar_link=str(services.get("avatar_link", "")),
        support_group=support_group,
        support_bots=tuple(support_bots),
    )
    if problems:
        raise SpecError(problems)
    return spec


def check_together(specs: list[Spec]) -> None:
    """Agents on one host need their own user, slot and bot, and must agree on the hostname."""
    problems = []
    seen: dict[tuple, Spec] = {}
    hostnames: dict[str, str] = {}
    for spec in specs:
        if spec.kind == "mac" and sum(other.host_alias == spec.host_alias for other in specs) > 1:
            problems.append(f"{spec.host_alias} is a Mac, and a Mac holds one agent")
        claims = (
            (f"slug {spec.slug} on {spec.host_alias}", (spec.host_alias, "slug", spec.slug)),
            (f"slot {spec.slot} on {spec.host_alias}", (spec.host_alias, "slot", spec.slot)),
            ("the same bot token", ("token", spec.bot_token_file.read_text().strip())),
            ("the same model key", ("key", spec.model_key_file.read_text().strip())),
        )
        for label, claim in claims:
            other = seen.setdefault(claim, spec)
            if other is not spec:  # display names can repeat, so they cannot tell agents apart
                problems.append(f"{other.agent_name} ({other.slug}) and {spec.agent_name} ({spec.slug}) share {label}")
        if hostnames.setdefault(spec.host_alias, spec.hostname) != spec.hostname:
            problems.append(f"{spec.host_alias} has two different hostnames")
    if problems:
        raise SpecError(problems)
