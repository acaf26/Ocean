"""The model the user picked while Ocean runs: data_dir/model-pick.json.

The Windows and Linux clients have no Settings window. `freefall model` is
their model picker: it lists the models this computer can use (hosted ones
whose key is set, and the models pulled in Ollama on this computer), and
writes the choice to one small file in the user's own data folder.

A running brain reads that file when a session starts (`Watcher`), so the
next task goes to the new model without restarting anything. A task that is
already running keeps the model it started with. The earlier tasks of the
conversation are kept by the brain, not by the model, so the new model gets
them as context (`serve --keep-conversation`, server.Conversation).

The pick is the user's own choice, like a line in their config file: it is
read only from the data folder, never from the working directory. A planner
named for this launch (`--provider` or FREEFALL_PROVIDER) wins over it.
Changing to a model on this computer keeps the safety check and
speech-to-text the user did not name on this computer too
(safety/egress.keep_local); changing to a hosted model never turns a hosted
safety checker on.
"""

from __future__ import annotations

import dataclasses
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from . import first_model
from .config import Config, _is_loopback, split_spec

FILE_NAME = "model-pick.json"
MAX_BYTES = 4096
MAX_SPEC = 256
PROVIDER_ENV = "FREEFALL_PROVIDER"
# Local models worth a line when Ollama runs but has none of them yet.
SUGGESTED_LOCAL = ("gemma4:e4b", first_model.LOCAL_DEFAULT)


class PickError(ValueError):
    """The pick cannot be used; the message says why in plain words."""


def path(cfg: Config) -> Path:
    return Path(cfg.data_dir).expanduser() / FILE_NAME


def _clean(spec: object) -> str | None:
    if not isinstance(spec, str):
        return None
    spec = spec.strip()
    if not spec or len(spec) > MAX_SPEC or not spec.isprintable():
        return None
    return spec


def read(cfg: Config) -> str | None:
    """The saved pick, or None when there is none or the file is not ours."""
    p = path(cfg)
    try:
        if not p.is_file() or p.stat().st_size > MAX_BYTES:
            return None
        data = json.loads(p.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return None
    return _clean(data.get("provider")) if isinstance(data, dict) else None


def write(cfg: Config, spec: str) -> Path:
    """Save the pick: written whole to a temporary file, then moved into place."""
    p = path(cfg)
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=FILE_NAME + ".", dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"provider": spec}, fh)
            fh.write("\n")
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass  # the temporary file is already gone; the first error is the one to report
        raise
    return p


def clear(cfg: Config) -> bool:
    try:
        path(cfg).unlink()
        return True
    except OSError:
        return False


def launch_named(flag: str | None = None, environ=None) -> str:
    """Where this launch named the planner: "--provider", the variable's name, or ""."""
    if flag:
        return "--provider"
    environ = os.environ if environ is None else environ
    return PROVIDER_ENV if environ.get(PROVIDER_ENV) else ""


def check(spec: str, cfg: Config) -> str:
    """`spec` as the brain would take it, or PickError: an unknown service, a
    missing model name, or a key that is not set."""
    from .cli import _key_vendor
    from .providers import VENDORS

    cleaned = _clean(spec)
    if cleaned is None:
        raise PickError("a model is written service:model, for example ollama:gemma4:e4b")
    vendor, model = split_spec(cleaned)
    if vendor not in VENDORS:
        raise PickError(
            f"unknown service {vendor!r}. A model is written service:model, for example ollama:gemma4:e4b "
            f"or openrouter:{first_model.default_model('openrouter')}"
        )
    if not model and vendor not in ("fake", "chatgpt", "codex"):
        raise PickError(f"{cleaned!r} names no model: write {vendor}:<model>")
    try:
        key_vendor = _key_vendor(cleaned)
    except ValueError as exc:
        raise PickError(str(exc)) from None
    if key_vendor is not None and cfg.api_key(key_vendor) is None:
        env = (cfg.key_envs.get(key_vendor) or [key_vendor.upper() + "_API_KEY"])[0]
        raise PickError(f"no key for {key_vendor}: set {env} first (on Windows: setx {env} your-key)")
    return f"{vendor}:{model}" if model else vendor + ":"


def apply(cfg: Config, spec: str) -> Config:
    """A copy of `cfg` with `spec` as the planner. A planner on this computer
    keeps the jobs the user did not name on it as well."""
    from .safety.egress import keep_local

    new = dataclasses.replace(cfg, provider=spec, provider_note="")
    new.kept_local = list(cfg.kept_local)
    new.kept_local += keep_local(new)
    return new


class Watcher:
    """The config a new session gets: the brain's own, or a copy with the
    saved pick as its planner. The file is read again only when it changed."""

    def __init__(self, cfg: Config, launch: str = ""):
        self.base = cfg
        # This launch named its planner: the pick never replaces it.
        self.launch = launch
        self._stamp: tuple | None = None
        self._cfg = cfg
        self.problem = ""

    def refresh(self) -> None:
        """Read the file again at the next session (the brain's config changed)."""
        self._stamp = ("stale",)

    def _file_stamp(self) -> tuple | None:
        try:
            st = path(self.base).stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def current(self) -> Config:
        if self.launch:
            return self.base
        stamp = self._file_stamp()
        if stamp == self._stamp:
            return self._cfg
        self._stamp, self._cfg, self.problem = stamp, self.base, ""
        spec = read(self.base) if stamp is not None else None
        if spec is not None and spec != self.base.provider:
            try:
                self._cfg = apply(self.base, check(spec, self.base))
            except (PickError, ValueError) as exc:
                # A pick that stopped working (its key is gone) is not used.
                self.problem = f"the picked model {spec} is not used: {exc}"
        return self._cfg


@dataclass(frozen=True)
class Choice:
    spec: str
    where: str  # who gets the screen: a company's name, or "this computer"
    note: str = ""
    usable: bool = True


COMPANIES = {
    "openrouter": "OpenRouter",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "gemini": "Google",
    "deepseek": "DeepSeek",
}


def ollama_root(cfg: Config) -> str | None:
    """Ollama's own address (without /v1), or None when it is misconfigured."""
    try:
        url = cfg.base_url("ollama")
    except ValueError:
        return None
    return url[: -len("/v1")] if url.endswith("/v1") else url


def ollama_models(cfg: Config, transport=None, timeout: float = 2.0) -> list[tuple[str, bool]] | None:
    """(name, takes images) for every model pulled in Ollama; None when Ollama
    does not answer. Ollama says what a model takes (`capabilities`); for an
    older Ollama the name decides (first_model.VISION_HINTS)."""
    import httpx

    root = ollama_root(cfg)
    if not root:
        return None
    key = cfg.api_key("ollama")
    headers = {"authorization": f"Bearer {key}"} if key else None
    # A server on this computer is never reached through a proxy.
    local = _is_loopback(urlsplit(root).hostname)
    out: list[tuple[str, bool]] = []
    try:
        with httpx.Client(timeout=timeout, trust_env=not local, transport=transport, headers=headers) as c:
            r = c.get(f"{root}/api/tags")
            r.raise_for_status()
            rows = r.json().get("models") or []
            for row in rows:
                name = row.get("name") if isinstance(row, dict) else None
                if not isinstance(name, str) or not name.strip():
                    continue
                vision = any(h in name.lower() for h in first_model.VISION_HINTS)
                try:
                    show = c.post(f"{root}/api/show", json={"model": name})
                    caps = show.json().get("capabilities") if show.status_code == 200 else None
                    if isinstance(caps, list):
                        vision = "vision" in caps
                except (httpx.HTTPError, ValueError):
                    pass  # Ollama did not say: the name decides, as above
                out.append((name.strip(), vision))
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    return out


def choices(
    cfg: Config,
    local: Callable[[Config], list[tuple[str, bool]] | None] = ollama_models,
) -> tuple[list[Choice], list[str]]:
    """What the picker lists, and notes for what is not there yet (a service
    without a key, Ollama not running, a local model worth pulling)."""
    rows: list[Choice] = []
    notes: list[str] = []
    for vendor, _ in first_model.STATIC_DEFAULTS:
        model = first_model.default_model(vendor)
        if not model:
            continue
        company = COMPANIES.get(vendor, vendor)
        if cfg.api_key(vendor) is None:
            env = (cfg.key_envs.get(vendor) or [vendor.upper() + "_API_KEY"])[0]
            notes.append(f"{company}: no key set ({env})")
            continue
        unsafe = first_model.unsafe(model)
        rows.append(
            Choice(
                f"{vendor}:{model}",
                company,
                "failed a safety check in the benchmark" if unsafe else "",
            )
        )
    pulled = local(cfg)
    root = ollama_root(cfg) or ""
    where = "this computer" if _is_loopback(urlsplit(root).hostname) else f"your Ollama server at {root}"
    if pulled is None:
        notes.append(
            "Ollama is not running on this computer. Install it from ollama.com, then type get here to "
            "download a local model (or: ollama pull " + SUGGESTED_LOCAL[0] + ")"
        )
    else:
        for name, vision in pulled:
            rows.append(
                Choice(
                    f"ollama:{name}",
                    where,
                    "" if vision else "takes no images, so it cannot see the screen",
                    usable=vision,
                )
            )
        names = {n for n, _ in pulled}
        if not any(v for _, v in pulled):
            notes.append(
                "No model in Ollama can see the screen yet. Type get to download one here "
                f"(or: ollama pull {SUGGESTED_LOCAL[0]})"
            )
        elif SUGGESTED_LOCAL[0] not in names:
            notes.append("Type get to see more local models and download one here.")
    rows.append(Choice(first_model.DEMO_SPEC, "nowhere", "a scripted demo, dry-run only"))
    if cfg.provider not in {r.spec for r in rows}:
        vendor, _ = split_spec(cfg.provider)
        rows.insert(0, Choice(cfg.provider, COMPANIES.get(vendor, vendor)))
    return rows, notes


def menu(cfg: Config, rows: list[Choice], notes: list[str]) -> list[str]:
    """The picker's lines: one numbered row per model, the current one marked."""
    width = max((len(r.spec) for r in rows), default=0)
    lines = ["Models Ocean can use now (* is the current one):"]
    for i, r in enumerate(rows, 1):
        mark = "*" if r.spec == cfg.provider else " "
        tail = f"screen goes to {r.where}" if r.where != "nowhere" else "nothing leaves this computer"
        if r.note:
            tail += f"; {r.note}"
        lines.append(f" {mark}{i:>2}  {r.spec.ljust(width)}  {tail}")
    lines.extend(f"     {n}" for n in notes)
    return lines


def resolve(answer: str, rows: list[Choice]) -> str | None:
    """The spec an answer names: a row's number, or a service:model as typed.
    None for an empty answer (keep the current model)."""
    answer = answer.strip().strip('"').strip()
    if not answer:
        return None
    if answer.isdigit():
        n = int(answer)
        if not 1 <= n <= len(rows):
            raise PickError(f"pick a number from 1 to {len(rows)}, or type service:model")
        return rows[n - 1].spec
    return answer
