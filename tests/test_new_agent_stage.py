"""Staging one agent: the right people, no leftovers from the base config, no lost secrets."""

import importlib.util
import pathlib
import sys
import types

import pytest

yaml = pytest.importorskip("yaml")
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_new_agent_spec import write

SOURCE = pathlib.Path(__file__).resolve().parent.parent / "devops/new-agent/new_agent.py"
_module = importlib.util.spec_from_file_location("new_agent", SOURCE)
new_agent = importlib.util.module_from_spec(_module)
_module.loader.exec_module(new_agent)


@pytest.fixture
def overlay(tmp_path):
    root = tmp_path / "overlay"
    for kind in ("skills/example", "plugins/example", "backup"):
        (root / kind).mkdir(parents=True)
    (root / "skills/example/.usage.json").write_text("{}")
    (root / "overlay.toml").write_text(
        'repo = "https://example.com/agent.git"\nref = "v1"\nextras = "all"\nmodel_key_env = ["MODEL_KEY"]\nsearch_key_env = ["EMBED_KEY", "RERANK_KEY"]\n')
    (root / "shared.env").write_text("SEARCH_KEY=search\nPRIVATE_KEY=never\n")
    (root / "config.yaml").write_text(yaml.safe_dump({
        "model": {"default": "chat"},
        "browser": {"executable_path": "/donor/chrome", "engine": "auto"},
        "telegram": {"reactions": True, "free_response_chats": "999", "group_allowed_chats": "-999"},
        "platforms": {"telegram": {"home_channel": {"chat_id": "999"}}},
    }))
    return root


def staged(tmp_path, overlay, **changes):
    out = tmp_path / "stage"
    out.mkdir()
    spec = new_agent.specs.load(write(tmp_path, **changes))
    new_agent.stage(spec, overlay, out, "restic-secret")
    return out


def test_config_points_at_this_owner_only(tmp_path, overlay):
    text = (staged(tmp_path, overlay) / "config.yaml").read_text()
    config = yaml.safe_load(text)
    assert "999" not in text and "/donor" not in text
    assert config["telegram"]["free_response_chats"] == "1001,2002"
    assert config["telegram"]["reactions"] is True
    assert config["platforms"]["telegram"]["home_channel"]["chat_id"] == "1001"
    assert config["model"] == {"default": "chat"}
    assert config["display"]["memory_notifications"] == "off"
    assert config["display"]["busy_ack_enabled"] is False


def test_only_named_shared_values_are_copied(tmp_path, overlay):
    out = staged(tmp_path, overlay, extra='[services]\nshared_env = ["SEARCH_KEY"]')
    env = new_agent.read_env(out / "hermes.env")
    assert env["SEARCH_KEY"] == "search" and env["MODEL_KEY"] == "key-one"
    assert env["EMBED_KEY"] == env["RERANK_KEY"] == "search-one"
    assert "PRIVATE_KEY" not in env


def test_unknown_shared_value_stops_the_build(tmp_path, overlay):
    with pytest.raises(SystemExit, match="NOT_THERE"):
        staged(tmp_path, overlay, extra='[services]\nshared_env = ["NOT_THERE"]')


def test_identity_and_first_run_skill_are_included(tmp_path, overlay):
    out = staged(tmp_path, overlay)
    soul = (out / "SOUL.md").read_text()
    assert "Example Owner" in soul and "{" not in soul
    assert (out / "skills/getting-started/SKILL.md").exists()
    assert not (out / "skills/example/.usage.json").exists()


def test_start_button_becomes_a_hello_only_in_a_private_telegram_chat(tmp_path, overlay):
    out = staged(tmp_path, overlay)
    assert "start-hello" in yaml.safe_load((out / "config.yaml").read_text())["plugins"]["enabled"]
    module = importlib.util.spec_from_file_location("start_hello", out / "plugins/start-hello/__init__.py")
    plugin = importlib.util.module_from_spec(module)
    module.loader.exec_module(plugin)

    def send(text, chat_type="dm", platform="telegram"):
        source = types.SimpleNamespace(platform=platform, chat_type=chat_type)
        return plugin.on_message(event=types.SimpleNamespace(source=source, text=text))

    assert send("/start")["action"] == "rewrite"
    assert send("/start@some_bot invite")["action"] == "rewrite"
    assert [send("hello"), send("/startle"), send(None), send("/start", "group"), send("/start", platform="slack")] == [None] * 5


def test_restic_password_is_kept_and_reused(tmp_path):
    spec = new_agent.specs.load(write(tmp_path))
    first = new_agent.restic_password(spec)
    assert first and new_agent.restic_password(spec) == first
    assert (tmp_path / "one.restic-password").stat().st_mode & 0o077 == 0


def mac_spec(tmp_path, name="one"):
    path = write(tmp_path, name=name)
    path.write_text(path.read_text().replace("[host]\n", '[host]\nkind = "mac"\n').replace(
        'hostname = "home.example.com"\n', ""))
    return path


def test_a_mac_gets_mac_scripts_facts_and_backup_paths(tmp_path, overlay):
    out = tmp_path / "stage"
    out.mkdir()
    new_agent.stage(new_agent.specs.load(mac_spec(tmp_path)), overlay, out, "restic-secret")
    assert "launchctl" in (out / "agent_setup.sh").read_text()
    facts = (out / "host.md").read_text()
    assert "own Mac" in facts and "osascript" in facts and "Runs the server" not in facts
    assert "looks after the Mac" in (out / "SOUL.md").read_text()
    assert 'SOURCES="$HOME/.hermes"' in (out / "backup/backup.conf").read_text()


def test_a_server_keeps_its_own_scripts_facts_and_backup_paths(tmp_path, overlay):
    out = staged(tmp_path, overlay)
    assert "systemctl" in (out / "agent_setup.sh").read_text()
    facts = (out / "host.md").read_text()
    assert "Runs the server: Example Operator" in facts and "osascript" not in facts
    assert 'SOURCES="/home/one/.hermes /srv/agents/one/profile"' in (out / "backup/backup.conf").read_text()


def test_a_mac_holds_one_agent_and_host_kind_is_checked(tmp_path):
    pair = [new_agent.specs.load(mac_spec(tmp_path, name)) for name in ("one", "two")]
    with pytest.raises(new_agent.specs.SpecError, match="one agent"):
        new_agent.specs.check_together(pair)
    path = mac_spec(tmp_path)
    path.write_text(path.read_text().replace('kind = "mac"', 'kind = "windows"'))
    with pytest.raises(new_agent.specs.SpecError, match="host.kind"):
        new_agent.specs.load(path)


def test_google_is_staged_only_when_asked_for_and_needs_a_client(tmp_path, overlay):
    assert not (staged(tmp_path, overlay) / "google").exists()
    (tmp_path / "stage").rename(tmp_path / "without")
    with pytest.raises(SystemExit, match="google-client.json"):
        staged(tmp_path, overlay, extra="[services]\ngoogle = true")
    (tmp_path / "stage").rename(tmp_path / "failed")
    (overlay / "google-client.json").write_text('{"installed": {}}')
    out = staged(tmp_path, overlay, extra="[services]\ngoogle = true")
    assert (out / "google/client.json").exists() and (out / "google/setup.sh").exists()
    assert (out / "skills/gog/SKILL.md").exists()
    assert "Google is ready to connect: yes" in (out / "host.md").read_text()


def test_support_group_reaches_the_gateway_and_keeps_mentions(tmp_path, overlay):
    group = "support_group = -3003\nsupport_bots = [4004]\n"
    out = staged(tmp_path, overlay, extra=group)
    telegram = yaml.safe_load((out / "config.yaml").read_text())["telegram"]
    env = new_agent.read_env(out / "hermes.env")
    assert telegram["allowed_chats"] == telegram["group_allowed_chats"] == "-3003"
    assert telegram["require_mention"] is True and "-3003" not in telegram["free_response_chats"]
    assert env["TELEGRAM_GROUP_ALLOWED_CHATS"] == "-3003"
    assert env["TELEGRAM_ALLOWED_USERS"] == "1001,2002,4004"
