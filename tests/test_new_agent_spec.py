"""The per-person spec refuses the mistakes that break a build or mix two people up."""

import dataclasses
import importlib.util
import pathlib
import sys

import pytest

SOURCE = pathlib.Path(__file__).resolve().parent.parent / "devops/new-agent/spec.py"
_module = importlib.util.spec_from_file_location("new_agent_spec", SOURCE)
spec = importlib.util.module_from_spec(_module)
sys.modules["new_agent_spec"] = spec
_module.loader.exec_module(spec)


def write(tmp_path, name="one", **changes):
    values = {
        "slug": name, "agent": name.title(), "tz": "America/Chicago", "telegram": "1001", "slot": 0,
        "token": f"token-{name}", "key": f"key-{name}", "search": f"search-{name}", "backup": f"S3_BUCKET=example-{name}", "mode": 0o600, "extra": "", "host": "box",
        "hostname": "home.example.com", "limit": "5",
    } | changes
    for kind in ("token", "key", "search", "backup"):
        file = tmp_path / f"{name}.{kind}"
        file.write_text(values[kind])
        file.chmod(values["mode"])
    path = tmp_path / f"{name}.toml"
    path.write_text(f"""
[owner]
name = "Example Owner"
telegram_id = {values['telegram']}
timezone = "{values['tz']}"
[agent]
slug = "{values['slug']}"
name = "{values['agent']}"
role = "personal assistant"
bot_token_file = "{name}.token"
model_key_file = "{name}.key"
search_key_file = "{name}.search"
backup_env_file = "{name}.backup"
daily_limit_usd = {values['limit']}
[host]
ssh_alias = "{values['host']}"
hostname = "{values['hostname']}"
slot = {values['slot']}
[operator]
name = "Example Operator"
telegram_id = 2002
{values['extra']}
""")
    return path


def problems(path):
    with pytest.raises(spec.SpecError) as caught:
        spec.load(path)
    return " ".join(caught.value.problems)


def test_valid_spec_loads(tmp_path):
    loaded = spec.load(write(tmp_path))
    assert loaded.home == "/home/one"
    assert loaded.browser_url == "https://home.example.com/one/browser/"


@pytest.mark.parametrize("change, expected", [
    ({"slug": "root"}, "agent.slug"),
    ({"slug": "Bad Name"}, "agent.slug"),
    ({"slug": "a;reboot"}, "agent.slug"),
    ({"tz": "Central"}, "owner.timezone"),
    ({"telegram": '"@someone"'}, "owner.telegram_id"),
    ({"telegram": "-100123"}, "owner.telegram_id"),
    ({"telegram": "true"}, "owner.telegram_id"),
    ({"hostname": "localhost"}, "host.hostname"),
    ({"slot": 10}, "host.slot"),
    ({"limit": "0"}, "daily_limit_usd"),
    ({"mode": 0o644}, "chmod 600"),
    ({"token": ""}, "is empty"),
])
def test_bad_values_are_named(tmp_path, change, expected):
    assert expected in problems(write(tmp_path, **change))


def test_every_problem_is_reported_at_once(tmp_path):
    found = problems(write(tmp_path, tz="Nowhere", slot=99))
    assert "timezone" in found and "slot" in found


def test_secret_in_the_spec_is_refused(tmp_path):
    fake = "sk-" + "a" * 24
    assert "looks like a key" in problems(write(tmp_path, extra=f'note = "{fake}"'))


def test_ports_never_overlap_across_slots(tmp_path):
    ports = []
    for slot in range(10):
        loaded = spec.load(write(tmp_path, f"agent{slot}", slot=slot))
        ports += [loaded.cdp_port, loaded.browser_port, loaded.dashboard_port]
    assert len(set(ports)) == len(ports)


def test_two_people_on_one_host(tmp_path):
    spec.check_together([spec.load(write(tmp_path, "one")), spec.load(write(tmp_path, "two", slot=1))])


@pytest.mark.parametrize("change, expected", [
    ({"slot": 0}, "slot"),
    ({"slot": 1, "slug": "one"}, "slug"),
    ({"slot": 1, "token": "token-one"}, "bot token"),
    ({"slot": 1, "key": "key-one"}, "model key"),
    ({"slot": 1, "hostname": "other.example.com"}, "hostnames"),
])
def test_two_people_cannot_share_identity(tmp_path, change, expected):
    pair = [spec.load(write(tmp_path, "one")), spec.load(write(tmp_path, "two", **change))]
    with pytest.raises(spec.SpecError, match=expected):
        spec.check_together(pair)


@pytest.mark.parametrize("change, expected", [
    ({"slot": 0}, "slot"),
    ({"slot": 1, "slug": "one"}, "slug"),
    ({"slot": 1, "token": "token-one"}, "bot token"),
    ({"slot": 1, "key": "key-one"}, "model key"),
])
def test_agents_with_the_same_display_name_still_cannot_share_identity(tmp_path, change, expected):
    pair = [spec.load(write(tmp_path, "one")), spec.load(write(tmp_path, "two", **change))]
    pair = [dataclasses.replace(one, agent_name="Scout") for one in pair]
    with pytest.raises(spec.SpecError, match=expected):
        spec.check_together(pair)
