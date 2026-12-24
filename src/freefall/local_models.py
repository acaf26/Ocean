"""Local models worth downloading: the list `freefall model get` shows, and
the download itself (through Ollama on this computer, no terminal needed).

The list is written by hand and dated (CATALOG_DATE). Each row is the newest
general model of its family in Ollama's library that takes images, in the
sizes an ordinary PC can hold; older families (LLaVA, Llama 3.2 Vision,
MiniCPM-V, Moondream, Qwen3-VL) are left out on purpose. Sizes are the
default tag's download size on ollama.com when the list was written.

Before showing it, the picker asks Ollama's registry about each tag
(`check`): the exact download size as offered now, or that the tag is no
longer offered. That request carries the model's name and nothing else, and
goes to the same registry the download comes from. When the registry cannot
be reached the dated sizes are shown and said to be from the list.

Memory need is an estimate: the download plus the room the model needs to
hold a screenshot and the conversation. None of these models has been
measured with this app.
"""

from __future__ import annotations

import json
import math
import os
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from urllib.parse import urlsplit

from .config import Config, _is_loopback

CATALOG_DATE = "2026-12-24"
REGISTRY = "https://registry.ollama.ai"
GB = 1000**3  # as ollama.com counts


@dataclass(frozen=True)
class Entry:
    tag: str  # what Ollama pulls
    family: str  # the family and who makes it
    download_gb: float  # default tag on ollama.com at CATALOG_DATE
    note: str = ""


CATALOG: tuple[Entry, ...] = (
    Entry("ministral-3:3b", "Ministral 3 (Mistral)", 3.0, "smallest and fastest"),
    Entry("qwen3.5:4b", "Qwen 3.5 (Alibaba)", 3.3),
    Entry("gemma4:e2b", "Gemma 4 (Google)", 4.6),
    Entry("ministral-3:8b", "Ministral 3 (Mistral)", 6.0),
    Entry("qwen3.5:9b", "Qwen 3.5 (Alibaba)", 6.6),
    Entry("mimo-v2.6:9b", "MiMo V2.6 (Xiaomi)", 6.6),
    Entry("gemma4:e4b", "Gemma 4 (Google)", 6.6),
    Entry("nemotron-3.5-bolt:e4b", "Nemotron 3.5 Bolt (NVIDIA)", 7.9, "built on Gemma 4"),
    Entry("gemma4:12b", "Gemma 4 (Google)", 8.0),
    Entry("ministral-3:14b", "Ministral 3 (Mistral)", 9.1),
    Entry("qwen3.8:27b", "Qwen 3.8 (Alibaba)", 17.7, "for a PC with 32 GB or a large graphics card"),
    Entry("gemma4:26b", "Gemma 4 (Google)", 18.7, "for a PC with 32 GB or a large graphics card"),
)


def need_gb(download_gb: float) -> float:
    """Rough memory the model takes while it works: its weights, plus room
    for one screenshot and the conversation."""
    return math.ceil(download_gb * 1.15 + 1.5)


def total_memory_gb() -> float | None:
    """This computer's memory, or None when it cannot be read."""
    try:
        if sys.platform == "win32":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return None
            total = status.ullTotalPhys
        else:
            total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (OSError, ValueError, AttributeError):
        return None
    return total / 1024**3 if total > 0 else None


def fit(need: float, total: float | None) -> str:
    """Plain words: does a model that needs `need` GB fit `total` GB?
    Windows and the other open programs take about 4 GB of it."""
    if total is None:
        return ""
    if need <= total - 4:
        return "fits"
    if need <= total - 2:
        return "tight: close other programs first"
    return "too big for this computer"


def _split(tag: str) -> tuple[str, str]:
    name, _, version = tag.partition(":")
    if "/" not in name:
        name = f"library/{name}"
    return name, version or "latest"


def check(tag: str, transport=None, timeout: float = 4.0) -> tuple[str, float | None]:
    """Ask Ollama's registry about a tag now. ("offered", download GB or
    None), ("gone", None) when it is no longer there, ("unknown", None) when
    the registry did not answer."""
    import httpx

    name, version = _split(tag)
    accept = "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json"
    try:
        with httpx.Client(timeout=timeout, transport=transport, headers={"accept": accept}) as c:
            r = c.get(f"{REGISTRY}/v2/{name}/manifests/{version}")
        if r.status_code == 404:
            return "gone", None
        if r.status_code != 200:
            return "unknown", None
        layers = r.json().get("layers")
    except (httpx.HTTPError, ValueError, AttributeError):
        return "unknown", None
    if not isinstance(layers, list) or not layers:
        return "offered", None  # a manifest of another shape: it exists, size not read
    total = 0
    for layer in layers:
        size = layer.get("size") if isinstance(layer, dict) else None
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            return "offered", None
        total += size
    return "offered", total / GB


@dataclass(frozen=True)
class Row:
    entry: Entry
    download_gb: float
    need_gb: float
    fit: str
    state: str  # "offered" | "gone" | "unknown" (registry not reached)
    pulled: bool

    @property
    def can_get(self) -> bool:
        return self.state != "gone" and not self.pulled


def rows(
    pulled: set[str] | None,
    total: float | None,
    live: Callable[[str], tuple[str, float | None]] | None = None,
) -> list[Row]:
    """The list as the screen shows it. `live` asks about one tag now
    (default: Ollama's registry, `check`); after the first tag it cannot
    answer for, the rest are not asked, so an offline computer waits once."""
    live = check if live is None else live
    out = []
    reachable = True
    for e in CATALOG:
        state, size = live(e.tag) if reachable else ("unknown", None)
        reachable = state != "unknown"
        gb = size if size else e.download_gb
        need = need_gb(gb)
        out.append(Row(e, gb, need, fit(need, total), state, e.tag in (pulled or set())))
    return out


def menu(table: list[Row], total: float | None) -> list[str]:
    """The download screen's lines."""
    lines = ["Local models that can see the screen, newest of each family (list of " + CATALOG_DATE + ")."]
    if total is None:
        lines.append("They run on this computer through Ollama; nothing is sent anywhere.")
    else:
        lines.append(
            f"They run on this computer through Ollama; nothing is sent anywhere. This computer has {total:.0f} GB of memory."
        )
    lines.append("")
    width = max(len(r.entry.tag) for r in table)
    fam = max(len(r.entry.family) for r in table)
    lines.append(f"      {'model'.ljust(width)}  {'family'.ljust(fam)}  download  memory")
    for i, r in enumerate(table, 1):
        tail = []
        if r.pulled:
            tail.append("already downloaded")
        if r.state == "gone":
            tail.append("Ollama no longer offers it")
        elif r.fit:
            tail.append(r.fit)
        if r.entry.note:
            tail.append(r.entry.note)
        lines.append(
            f"  {i:>2}  {r.entry.tag.ljust(width)}  {r.entry.family.ljust(fam)}  "
            f"{r.download_gb:>5.1f} GB  about {r.need_gb:.0f} GB  {'; '.join(tail)}".rstrip()
        )
    lines.append("")
    if any(r.state == "unknown" for r in table):
        lines.append("Ollama's registry did not answer, so sizes are the ones from the list, not checked now.")
    else:
        lines.append("Download sizes were checked with Ollama's registry just now.")
    lines.append("Memory is an estimate. Without a graphics card a step can take from tens of seconds to minutes.")
    return lines


class PullError(Exception):
    """Plain words for the user."""


def pull(cfg: Config, tag: str, transport=None) -> Iterator[tuple[str, int, int]]:
    """Download `tag` with the Ollama this app is set to use. Yields
    (status, bytes done, bytes in all) as Ollama reports them; raises
    PullError with what went wrong."""
    import httpx

    from .model_pick import ollama_root

    root = ollama_root(cfg)
    if not root:
        raise PullError("the Ollama address in the config is not usable")
    key = cfg.api_key("ollama")
    headers = {"authorization": f"Bearer {key}"} if key else None
    local = _is_loopback(urlsplit(root).hostname)
    # No read timeout: a large layer can go quiet while Ollama verifies it.
    timeout = httpx.Timeout(10.0, read=None)
    try:
        with (
            httpx.Client(timeout=timeout, trust_env=not local, transport=transport, headers=headers) as c,
            c.stream("POST", f"{root}/api/pull", json={"model": tag, "stream": True}) as r,
        ):
            if r.status_code != 200:
                r.read()
                raise PullError(_ollama_error(r.text) or f"Ollama answered {r.status_code}")
            for line in r.iter_lines():
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict):
                    continue
                if item.get("error"):
                    raise PullError(str(item["error"])[:300])
                done, total = item.get("completed"), item.get("total")
                yield (
                    str(item.get("status") or ""),
                    done if isinstance(done, int) else 0,
                    total if isinstance(total, int) else 0,
                )
    except httpx.ConnectError as exc:
        raise PullError(
            "Ollama is not running on this computer. Install it from ollama.com (or start it from the "
            "Start menu), then try again"
        ) from exc
    except httpx.HTTPError as exc:
        raise PullError(
            f"the download stopped: {type(exc).__name__}. Try again; Ollama continues where it stopped"
        ) from exc


def _ollama_error(text: str) -> str:
    try:
        data = json.loads(text)
    except ValueError:
        return ""
    return str(data.get("error") or "")[:300] if isinstance(data, dict) else ""


def progress_lines(events: Iterator[tuple[str, int, int]]) -> Iterator[str]:
    """One line per ten percent of the largest file, and each new step."""
    last_status, last_tenth, biggest = "", -1, 0
    for status, done, total in events:
        if total and total >= biggest:
            if total > biggest:
                biggest, last_tenth = total, -1
            tenth = done * 10 // total
            if tenth > last_tenth:
                last_tenth = tenth
                yield f"  {tenth * 10:>3}%  {done / GB:.1f} of {total / GB:.1f} GB"
        elif (
            not total
            and status
            and status != last_status
            and (status == "pulling manifest" or not status.startswith("pulling "))
        ):
            yield f"  {status}"
        last_status = status
