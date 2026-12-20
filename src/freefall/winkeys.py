"""API keys saved by `freefall keys` (the settings screen of the Windows
launcher), kept in Windows Credential Manager.

Each key is one generic credential of the signed-in Windows account, named
`Freefall:<VARIABLE>` (for example `Freefall:OPENROUTER_API_KEY`). Windows
encrypts it with that account's logon secret (DPAPI); nothing is written to
the data folder, a config file or the registry environment. The same entries
show in Control Panel > Credential Manager > Windows Credentials, where they
can also be removed.

A saved key wins over the same variable in the environment; the environment
(and the user variables winenv.py reads) stays the fallback for a provider
with no saved key. The brain asks again whenever a session starts, so a key
pasted while it runs is used by the next task.

Only advapi32 through ctypes: the installer's pruned pywin32 has no win32cred.
Values never reach a log, a note or an error message.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable, MutableMapping
from typing import Protocol

TARGET_PREFIX = "Freefall:"
OPT_OUT_ENV = "FREEFALL_NO_SAVED_KEYS"  # =1: never read saved keys (tests, CI)

# The providers the settings screen offers, in its order: name, key variable.
PROVIDERS: tuple[tuple[str, str], ...] = (
    ("OpenRouter", "OPENROUTER_API_KEY"),
    ("OpenAI", "OPENAI_API_KEY"),
    ("Anthropic", "ANTHROPIC_API_KEY"),
    ("Gemini", "GEMINI_API_KEY"),
    ("DeepSeek", "DEEPSEEK_API_KEY"),
)

MAX_KEY_CHARS = 1000  # a credential blob holds 2560 bytes; keys are far shorter


class KeyStoreError(Exception):
    """Plain words for the user. Never holds a key value."""


class Store(Protocol):
    def read(self, name: str) -> str | None: ...
    def write(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> bool: ...


def clean(value: str) -> str:
    """The key as it is saved: stripped, one printable ASCII word."""
    value = (value or "").strip().strip('"').strip("'").strip()
    if not value:
        raise KeyStoreError("no key was entered")
    if len(value) > MAX_KEY_CHARS:
        raise KeyStoreError(f"that is longer than {MAX_KEY_CHARS} characters, so it is not an API key")
    if any(not ("!" <= ch <= "~") for ch in value):
        raise KeyStoreError("an API key has no spaces, line breaks or non-English characters; paste the key alone")
    return value


class MemoryStore:
    """For tests: the same behaviour, in a dict."""

    def __init__(self, items: dict[str, str] | None = None):
        self.items = dict(items or {})

    def read(self, name: str) -> str | None:
        return self.items.get(name)

    def write(self, name: str, value: str) -> None:
        self.items[name] = value

    def delete(self, name: str) -> bool:
        return self.items.pop(name, None) is not None


class CredentialManager:
    """Generic credentials of the current user (CredWriteW and friends)."""

    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2  # this computer only, never roamed
    ERROR_NOT_FOUND = 1168

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class CREDENTIALW(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        self._ctypes = ctypes
        self._cred = CREDENTIALW
        pcred = ctypes.POINTER(CREDENTIALW)
        api = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(pcred)]
        api.CredReadW.restype = wintypes.BOOL
        api.CredWriteW.argtypes = [pcred, wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        self._api = api

    def _fail(self, what: str) -> KeyStoreError:
        code = self._ctypes.get_last_error()  # type: ignore[attr-defined]
        return KeyStoreError(f"Windows Credential Manager could not {what} (error {code})")

    def read(self, name: str) -> str | None:
        ctypes = self._ctypes
        found = ctypes.POINTER(self._cred)()
        if not self._api.CredReadW(TARGET_PREFIX + name, self.CRED_TYPE_GENERIC, 0, ctypes.byref(found)):
            if ctypes.get_last_error() == self.ERROR_NOT_FOUND:  # type: ignore[attr-defined]
                return None
            raise self._fail("read the saved key")
        try:
            cred = found.contents
            blob = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
        finally:
            self._api.CredFree(found)
        try:
            return blob.decode("utf-16-le") or None
        except UnicodeDecodeError:
            return None

    def write(self, name: str, value: str) -> None:
        ctypes = self._ctypes
        blob = value.encode("utf-16-le")
        buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = self._cred()
        cred.Type = self.CRED_TYPE_GENERIC
        cred.TargetName = TARGET_PREFIX + name
        cred.Comment = "API key saved by Freefall"
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = self.CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = name
        if not self._api.CredWriteW(ctypes.byref(cred), 0):
            raise self._fail("save the key")

    def delete(self, name: str) -> bool:
        if self._api.CredDeleteW(TARGET_PREFIX + name, self.CRED_TYPE_GENERIC, 0):
            return True
        if self._ctypes.get_last_error() == self.ERROR_NOT_FOUND:  # type: ignore[attr-defined]
            return False
        raise self._fail("remove the saved key")


def store() -> Store | None:
    """The key store of this computer; None where there is none (not Windows)."""
    if sys.platform != "win32":
        return None
    return CredentialManager()


class Saved:
    """Puts the saved keys into the process environment, where the config
    reads keys, and takes them out again when they are deleted."""

    def __init__(self, names: Iterable[str], backend: Store | None = None, environ=None):
        self.names = list(dict.fromkeys(n for n in names if n))
        self.backend = backend
        self.environ: MutableMapping[str, str] = os.environ if environ is None else environ
        self._before: dict[str, str | None] = {}  # what the environment held under a name we set
        self.problem = ""

    def apply(self) -> list[str]:
        """Read the store now. Returns the names that hold a saved key."""
        self.problem = ""
        if self.environ.get(OPT_OUT_ENV, "").strip() == "1":
            return []
        if self.backend is None:
            try:
                self.backend = store()
            except Exception as exc:  # no advapi32, a locked-down account
                self.problem = f"saved keys cannot be read: {exc}"
                return list(self._before)
            if self.backend is None:
                return []
        for name in self.names:
            try:
                value = self.backend.read(name)
            except KeyStoreError as exc:
                self.problem = str(exc)
                continue  # keep what the environment has
            if value:
                if name not in self._before:
                    self._before[name] = self.environ.get(name)
                self.environ[name] = value
            elif name in self._before:
                before = self._before.pop(name)
                if before is None:
                    self.environ.pop(name, None)
                else:
                    self.environ[name] = before
        return list(self._before)
