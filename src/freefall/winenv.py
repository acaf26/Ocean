"""Provider keys from the Windows user environment (HKCU\\Environment).

A key set with setx or the Settings dialog after login reaches only programs
started after Explorer reads it again: the Start menu entry and the brain it
starts still have the old environment, so the brain said "no key". On
Windows, `freefall serve` fills each key variable that is missing from its
own environment from HKCU\\Environment, before its notes are computed.

Only the key variables the config already trusts are read (cfg.key_envs):
never base URLs (they decide where the screen goes) and never model choices.
A variable set in the process always wins. Values are never printed; the
notes name the variable only. HKLM is not read. Opt out with
FREEFALL_NO_USER_ENV_KEYS=1.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterable, MutableMapping

OPT_OUT_ENV = "FREEFALL_NO_USER_ENV_KEYS"

# The same numbers as winreg.REG_SZ and winreg.REG_EXPAND_SZ, so the check
# runs (and is tested) on any OS.
REG_SZ = 1
REG_EXPAND_SZ = 2

# read(name) -> (value, registry type), or None when there is no such value.
Reader = Callable[[str], "tuple[object, int] | None"]


def _nothing(_name: str) -> tuple[object, int] | None:
    return None


def registry_reader() -> Reader:
    """HKCU\\Environment on Windows; elsewhere a reader that finds nothing."""
    if sys.platform != "win32":
        return _nothing
    import winreg  # Windows only

    def read(name: str) -> tuple[object, int] | None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, kind = winreg.QueryValueEx(key, name)
        except OSError:
            return None
        return value, kind

    return read


def fill_keys(
    names: Iterable[str],
    environ: MutableMapping[str, str] | None = None,
    read: Reader | None = None,
) -> list[str]:
    """Set each of `names` that is missing or empty in `environ` from the
    user environment. Only string values (REG_SZ, REG_EXPAND_SZ, taken as
    written, never expanded) that are not blank after stripping are used.
    Returns the names it filled, in order, each once."""
    environ = os.environ if environ is None else environ
    if environ.get(OPT_OUT_ENV, "").strip() == "1":
        return []
    read = registry_reader() if read is None else read
    filled: list[str] = []
    for name in names:
        if not name or name in filled or environ.get(name):
            continue
        found = read(name)
        if found is None:
            continue
        value, kind = found
        if kind not in (REG_SZ, REG_EXPAND_SZ) or not isinstance(value, str):
            continue
        value = value.strip()
        if not value:
            continue
        environ[name] = value
        filled.append(name)
    return filled


def key_names(key_envs: dict[str, list[str]]) -> list[str]:
    """Every key variable the config names, in order, each once."""
    names: list[str] = []
    for envs in key_envs.values():
        for name in envs:
            if name not in names:
                names.append(name)
    return names
