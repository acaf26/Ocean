"""The download screen (`freefall model get`, local_models.py): current local
models that take images, what each needs, and the download through Ollama."""

import json
from types import SimpleNamespace

import httpx
import pytest

from freefall import cli, local_models, model_pick
from freefall.config import Config


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    for name in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "FREEFALL_PROVIDER", "FREEFALL_OLLAMA_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FREEFALL_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FREEFALL_NO_SAVED_KEYS", "1")
    return Config(data_dir=str(tmp_path))


def test_the_list_is_current_small_enough_and_has_one_row_per_tag():
    tags = [e.tag for e in local_models.CATALOG]
    assert len(tags) == len(set(tags)) and "gemma4:e4b" in tags
    families = {e.family for e in local_models.CATALOG}
    assert len(families) >= 5, "more than Gemma"
    # The families the list replaces are not offered.
    for old in ("llava", "llama3.2-vision", "minicpm-v", "moondream", "qwen3-vl", "gemma3"):
        assert not any(t.startswith(old) for t in tags), old
    # A 16 GB PC has several that fit and is told which are too big; a
    # 12 GB PC is told which are tight.
    fits = [local_models.fit(local_models.need_gb(e.download_gb), 16) for e in local_models.CATALOG]
    assert fits.count("fits") >= 5 and any(f.startswith("too big") for f in fits)
    assert any(
        local_models.fit(local_models.need_gb(e.download_gb), 12).startswith("tight") for e in local_models.CATALOG
    )
    assert local_models.fit(12, None) == ""


def registry(found):
    def handler(request):
        assert request.url.host == "registry.ollama.ai"
        assert not request.content and "authorization" not in request.headers
        tag = request.url.path.removeprefix("/v2/library/").replace("/manifests/", ":")
        if tag not in found:
            return httpx.Response(404, json={"errors": []})
        return httpx.Response(200, json=found[tag])

    return httpx.MockTransport(handler)


def test_the_registry_gives_the_size_offered_now_or_says_a_tag_is_gone():
    t = registry(
        {
            "gemma4:e4b": {"layers": [{"size": 9_000_000_000}, {"size": 600_000_000}, {"size": 500}]},
            "qwen3.5:4b": {"manifests": [{"digest": "sha256:x"}]},
            "odd:1": {"layers": [{"size": "big"}]},
        }
    )
    state, gb = local_models.check("gemma4:e4b", transport=t)
    assert state == "offered" and gb == pytest.approx(9.6, abs=0.01)
    assert local_models.check("qwen3.5:4b", transport=t) == ("offered", None)
    assert local_models.check("odd:1", transport=t) == ("offered", None)
    assert local_models.check("gone:1", transport=t) == ("gone", None)

    def down(request):
        raise httpx.ConnectError("no network")

    assert local_models.check("gemma4:e4b", transport=httpx.MockTransport(down)) == ("unknown", None)


def test_the_screen_shows_size_memory_and_fit_and_says_where_sizes_come_from():
    live = {"gemma4:e4b": ("offered", 9.6), "qwen3.5:4b": ("gone", None)}
    table = local_models.rows({"ministral-3:3b"}, 16, live=lambda tag: live.get(tag, ("offered", None)))
    lines = local_models.menu(table, 16)
    assert all(line.isascii() for line in lines), "cmd.exe prints these"
    text = "\n".join(lines)
    assert "This computer has 16 GB of memory" in text and "checked with Ollama's registry just now" in text
    e4b = next(line for line in lines if " gemma4:e4b " in line)
    assert "9.6 GB" in e4b and "about 13 GB" in e4b and "tight" in e4b
    assert "already downloaded" in next(line for line in lines if " ministral-3:3b " in line)
    assert "Ollama no longer offers it" in next(line for line in lines if " qwen3.5:4b " in line)
    assert "too big for this computer" in next(line for line in lines if " qwen3.8:27b " in line)
    # No answer from the registry: the dated sizes, and it says so.
    offline = local_models.menu(local_models.rows(set(), None, live=lambda tag: ("unknown", None)), None)
    assert "not checked now" in "\n".join(offline) and "memory." not in offline[1]


def ollama_server(pulled, events=None, status=200):
    """A fake Ollama: /api/tags, /api/show and a streaming /api/pull."""
    seen = []

    def handler(request):
        seen.append((request.url.path, request.content))
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": n} for n in pulled]})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "vision"]})
        assert request.url.path == "/api/pull"
        body = json.loads(request.content)
        if status != 200:
            return httpx.Response(status, json={"error": "pull model manifest: file does not exist"})
        pulled.append(body["model"])
        lines = events or [
            {"status": "pulling manifest"},
            {"status": "pulling aaa", "total": 4_000_000_000, "completed": 0},
            {"status": "pulling aaa", "total": 4_000_000_000, "completed": 2_100_000_000},
            {"status": "pulling aaa", "total": 4_000_000_000, "completed": 4_000_000_000},
            {"status": "pulling bbb", "total": 500, "completed": 500},
            {"status": "verifying sha256 digest"},
            {"status": "success"},
        ]
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines) + "\n")

    return httpx.MockTransport(handler), seen


def test_the_download_reports_progress_and_ollamas_error_in_plain_words(cfg):
    t, seen = ollama_server([])
    lines = list(local_models.progress_lines(local_models.pull(cfg, "qwen3.5:4b", transport=t)))
    assert json.loads(seen[-1][1]) == {"model": "qwen3.5:4b", "stream": True}
    assert lines[0] == "  pulling manifest"
    assert "    0%  0.0 of 4.0 GB" in lines and "   50%  2.1 of 4.0 GB" in lines and "  100%  4.0 of 4.0 GB" in lines
    assert lines[-2:] == ["  verifying sha256 digest", "  success"]
    assert not any("bbb" in line or "500" in line for line in lines), "small files are not progress"

    t, _ = ollama_server([], status=404)
    with pytest.raises(local_models.PullError, match="file does not exist"):
        list(local_models.pull(cfg, "nothing:1", transport=t))
    t, _ = ollama_server([], events=[{"status": "pulling manifest"}, {"error": "no space left on device"}])
    with pytest.raises(local_models.PullError, match="no space left"):
        list(local_models.pull(cfg, "qwen3.5:4b", transport=t))

    def refused(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(local_models.PullError, match="Ollama is not running"):
        list(local_models.pull(cfg, "qwen3.5:4b", transport=httpx.MockTransport(refused)))


def get(cfg, monkeypatch, pulled, answers, spec=None, action="get"):
    """Run `freefall model get` against a fake Ollama and an offline registry."""
    t, seen = ollama_server(pulled)
    real_models, real_pull = model_pick.ollama_models, local_models.pull
    monkeypatch.setattr(model_pick, "ollama_models", lambda c, **k: real_models(c, transport=t))
    monkeypatch.setattr(local_models, "pull", lambda c, tag: real_pull(c, tag, transport=t))
    monkeypatch.setattr(local_models, "check", lambda tag: ("unknown", None))
    monkeypatch.setattr(local_models, "rows", lambda p, total: REAL_ROWS(p, 16))
    monkeypatch.setattr(cli, "_config_from_args", lambda args: cfg)
    it = iter(answers)
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return next(it)

    code = cli.cmd_model(SimpleNamespace(action=action, spec=spec, config=None), ask=ask)
    return code, asked, [p for p, _ in seen]


REAL_ROWS = local_models.rows


def test_get_downloads_the_picked_model_and_offers_to_use_it(cfg, monkeypatch, capsys):
    pulled = []
    row = next(i for i, e in enumerate(local_models.CATALOG, 1) if e.tag == "qwen3.5:4b")
    code, asked, paths = get(cfg, monkeypatch, pulled, [str(row), "", ""])
    out = capsys.readouterr().out
    assert code == 0 and pulled == ["qwen3.5:4b"] and "/api/pull" in paths
    assert "Download qwen3.5:4b, 3.3 GB?" in asked[1] and "Use qwen3.5:4b now?" in asked[2]
    assert "100%" in out and "qwen3.5:4b is downloaded." in out
    assert "Model: ollama:qwen3.5:4b. Nothing leaves this computer." in out
    assert model_pick.read(cfg) == "ollama:qwen3.5:4b"


def test_get_asks_before_downloading_and_enter_or_n_changes_nothing(cfg, monkeypatch, capsys):
    pulled = []
    assert get(cfg, monkeypatch, pulled, [""])[0] == 0
    code, asked, paths = get(cfg, monkeypatch, pulled, [str(len(local_models.CATALOG)), "n"])
    assert code == 0 and pulled == [] and "/api/pull" not in paths
    assert "too big for this computer's memory" in asked[1]
    assert "Nothing downloaded." in capsys.readouterr().out
    assert model_pick.read(cfg) is None


def test_a_model_already_there_is_not_downloaded_again_and_from_the_picker_get_opens_the_screen(
    cfg, monkeypatch, capsys
):
    pulled = ["gemma4:e4b"]
    code, asked, paths = get(cfg, monkeypatch, pulled, ["get", "gemma4:e4b", "n"], action=None)
    out = capsys.readouterr().out
    assert code == 0 and "/api/pull" not in paths
    assert "type get to download a local model" in asked[0]
    assert "gemma4:e4b is already downloaded." in out and "Model unchanged" in out


def test_get_with_a_name_is_for_scripts_and_a_bad_name_is_refused(cfg, monkeypatch, capsys):
    pulled = []
    code, asked, _ = get(cfg, monkeypatch, pulled, [], spec="ministral-3:3b")
    assert code == 0 and asked == [] and pulled == ["ministral-3:3b"]
    assert "To use it: freefall model set ollama:ministral-3:3b" in capsys.readouterr().out
    assert get(cfg, monkeypatch, pulled, [], spec="rm -rf; x")[0] == 1
    assert get(cfg, monkeypatch, pulled, [], spec="99")[0] == 1


def test_without_ollama_the_list_still_shows_and_says_what_to_install(cfg, monkeypatch, capsys):
    monkeypatch.setattr(model_pick, "ollama_models", lambda c, **k: None)
    monkeypatch.setattr(local_models, "check", lambda tag: ("unknown", None))
    monkeypatch.setattr(cli, "_config_from_args", lambda args: cfg)
    code = cli.cmd_model(SimpleNamespace(action="get", spec=None, config=None), ask=lambda p: "1")
    out = capsys.readouterr().out
    assert code == 1 and "gemma4:e4b" in out and "Install it from ollama.com" in out


def test_an_offline_computer_asks_the_registry_once():
    asked = []

    def live(tag):
        asked.append(tag)
        return "unknown", None

    table = local_models.rows(set(), 16, live=live)
    assert len(asked) == 1 and all(r.state == "unknown" for r in table)
