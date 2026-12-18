"""Provider keys from the Windows user environment (DESIGN-2.md D4).

A key set at User scope after login never reached the Start menu entry or
the brain it starts (Explorer keeps its old environment), so the brain said
"no key". On Windows, `freefall serve` now fills each missing key variable
from HKCU\\Environment. These tests inject the registry reader, so they run
on any OS; nothing here reads the real registry or prints a key.
"""

import sys

import pytest

from freefall import winenv
from freefall.cli import _fill_user_env_keys, serve_notes
from freefall.config import Config
from freefall.winenv import REG_EXPAND_SZ, REG_SZ, fill_keys, key_names

SECRET = "sk-or-v1-" + "7" * 40  # stand-in, never a real key


def reader(values):
    """A registry with these (value, type) pairs; records every name read."""
    asked = []

    def read(name):
        asked.append(name)
        return values.get(name)

    read.asked = asked
    return read


def test_only_missing_key_variables_are_filled():
    env = {"OPENAI_API_KEY": "from-the-process", "ANTHROPIC_API_KEY": ""}
    read = reader(
        {
            "OPENROUTER_API_KEY": (f"  {SECRET}\n", REG_SZ),
            "OPENAI_API_KEY": ("from-the-registry", REG_SZ),
            "ANTHROPIC_API_KEY": ("sk-ant-x", REG_EXPAND_SZ),
            "GEMINI_API_KEY": ("   ", REG_SZ),
            "DEEPSEEK_API_KEY": (1234, 4),  # REG_DWORD
            "GOOGLE_API_KEY": (b"bytes", 3),  # REG_BINARY
        }
    )
    names = [
        "OPENROUTER_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "DEEPSEEK_API_KEY",
        "GOOGLE_API_KEY",
        "OPENROUTER_API_KEY",
        "MISSING_API_KEY",
    ]
    filled = fill_keys(names, environ=env, read=read)
    assert filled == ["OPENROUTER_API_KEY", "ANTHROPIC_API_KEY"]
    assert env["OPENROUTER_API_KEY"] == SECRET, "stripped"
    assert env["OPENAI_API_KEY"] == "from-the-process", "a set process variable always wins"
    assert env["ANTHROPIC_API_KEY"] == "sk-ant-x", "an empty process variable counts as missing"
    for skipped in ("GEMINI_API_KEY", "DEEPSEEK_API_KEY", "GOOGLE_API_KEY", "MISSING_API_KEY"):
        assert skipped not in env, skipped
    assert "OPENAI_API_KEY" not in read.asked, "a set variable is not even read"
    assert read.asked.count("OPENROUTER_API_KEY") == 1


def test_the_opt_out_reads_nothing():
    env = {winenv.OPT_OUT_ENV: "1"}
    read = reader({"OPENROUTER_API_KEY": (SECRET, REG_SZ)})
    assert fill_keys(["OPENROUTER_API_KEY"], environ=env, read=read) == []
    assert read.asked == [] and "OPENROUTER_API_KEY" not in env


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_other_systems_read_nothing(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    env = {}
    assert winenv.registry_reader()("OPENROUTER_API_KEY") is None
    assert fill_keys(["OPENROUTER_API_KEY"], environ=env) == [] and env == {}


def test_only_the_configs_key_names_are_read_never_base_urls():
    cfg = Config(provider="openrouter:x/y", decider="local")
    cfg.set_key_env("openrouter", "MY_ROUTER_KEY")
    names = key_names(cfg.key_envs)
    assert "MY_ROUTER_KEY" in names and "OPENROUTER_API_KEY" in names
    assert len(names) == len(set(names))
    assert not any("BASE_URL" in n or "MODEL" in n or n.startswith("FREEFALL_PROVIDER") for n in names), names
    for default in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY"):
        assert default in names


def _clear(monkeypatch, cfg):
    # setenv(""), not delenv: monkeypatch then removes what the fill sets.
    for name in key_names(cfg.key_envs):
        monkeypatch.setenv(name, "")
    monkeypatch.delenv("FREEFALL_APP_KEYS", raising=False)
    monkeypatch.delenv(winenv.OPT_OUT_ENV, raising=False)


def test_serve_says_the_key_came_from_the_user_environment_and_never_shows_it(monkeypatch, capsys):
    cfg = Config(provider="openrouter:x/y", decider="local")
    _clear(monkeypatch, cfg)
    monkeypatch.setattr(sys, "platform", "win32")
    filled = _fill_user_env_keys(cfg, read=reader({"OPENROUTER_API_KEY": (SECRET, REG_SZ)}))
    assert filled == ["OPENROUTER_API_KEY"]
    notes = serve_notes(cfg, filled)
    assert notes[-1] == "model openrouter:x/y uses OPENROUTER_API_KEY, from your Windows user environment variables"
    assert not any(SECRET in n for n in notes)
    assert SECRET not in capsys.readouterr().out
    # A key the process had itself is still "from this environment".
    assert serve_notes(cfg, [])[-1].endswith("from this environment")


def test_a_key_missing_everywhere_says_to_add_it_and_restart_freefall(monkeypatch):
    cfg = Config(provider="openrouter:x/y", decider="local")
    _clear(monkeypatch, cfg)
    monkeypatch.setattr(sys, "platform", "win32")
    assert _fill_user_env_keys(cfg, read=reader({})) == []
    note = serve_notes(cfg, [])[-1]
    assert "needs OPENROUTER_API_KEY" in note and "user environment variables" in note
    assert "restart Freefall" in note and "both the brain" not in note
