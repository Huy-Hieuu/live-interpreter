"""System-wide hotkeys through the hotkey service of macOS. It reports the registered keys only,
so no permission to watch the keyboard is needed. No Qt here."""

from __future__ import annotations

import ctypes
import ctypes.util
import sys
from collections.abc import Callable, Sequence
from typing import Any

MODIFIERS = {"cmd": 0x100, "shift": 0x200, "option": 0x800, "ctrl": 0x1000}
SIGNS = {"ctrl": "\u2303", "option": "\u2325", "shift": "\u21e7", "cmd": "\u2318"}
# Positions on the keyboard, named by their letter on the American layout
_LETTERS = dict(zip("asdfhgzxcv", range(10), strict=True)) | dict(
    zip("bqweryt123465=97-80]ou[ip", range(11, 36), strict=True)
)
KEYS = _LETTERS | {"l": 37, "j": 38, "k": 40, "n": 45, "m": 46, "space": 49}
# Only this program gets the keys, and macOS reports keys that another one holds in this way
_EXCLUSIVE = 1
_KEYBOARD, _PRESSED = int.from_bytes(b"keyb", "big"), 5
_PARAM, _TYPE_ID = int.from_bytes(b"----", "big"), int.from_bytes(b"hkid", "big")
_SIGNATURE = int.from_bytes(b"LiCo", "big")


def parse(keys: str) -> tuple[int, int]:
    """`ctrl+option+h` as key code and modifiers; raises ValueError."""
    *modifiers, key = keys.lower().replace(" ", "").split("+")
    if not modifiers or key not in KEYS or any(name not in MODIFIERS for name in modifiers):
        raise ValueError(
            f"{keys!r} is not a hotkey; use {', '.join(SIGNS)} and a letter or digit, "
            "such as ctrl+option+h"
        )
    return KEYS[key], sum(MODIFIERS[name] for name in set(modifiers))


def label(keys: str) -> str:
    """`ctrl+option+h` as macOS writes it."""
    *modifiers, key = keys.lower().replace(" ", "").split("+")
    return "".join(sign for name, sign in SIGNS.items() if name in modifiers) + key.upper()


class _EventType(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint32), ("event", ctypes.c_uint32)]


class _HotKeyId(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


_Handler = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


class Hotkeys:
    """Registered from `register` until `release`. Actions run on the main thread."""

    def __init__(self) -> None:
        self._actions: dict[int, Callable[[], None]] = {}
        self._registered: list[ctypes.c_void_p] = []
        self._carbon: Any = None
        self._handler = _Handler(self._pressed)  # kept, because the system calls it later

    def register(self, wanted: Sequence[tuple[str, Callable[[], None]]]) -> list[str]:
        """Registers each combination; those that cannot be used, with the reason."""
        problems = []
        if sys.platform != "darwin":
            return ["hotkeys need macOS"] if wanted else []
        self._load()
        for number, (keys, action) in enumerate(wanted, 1):
            try:
                code, modifiers = parse(keys)
            except ValueError as exc:
                problems.append(str(exc))
                continue
            reference = ctypes.c_void_p()
            status = self._carbon.RegisterEventHotKey(
                code,
                modifiers,
                _HotKeyId(_SIGNATURE, number),
                self._carbon.GetApplicationEventTarget(),
                _EXCLUSIVE,
                ctypes.byref(reference),
            )
            if status:
                problems.append(f"the hotkey {label(keys)} is used by another program")
                continue
            self._registered.append(reference)
            self._actions[number] = action
        return problems

    def release(self) -> None:
        for reference in self._registered:
            self._carbon.UnregisterEventHotKey(reference)
        self._registered.clear()
        self._actions.clear()

    def _load(self) -> None:
        if self._carbon is not None:
            return
        carbon = self._carbon = ctypes.CDLL(ctypes.util.find_library("Carbon"))
        void_p, u32 = ctypes.c_void_p, ctypes.c_uint32
        carbon.GetApplicationEventTarget.restype = void_p
        carbon.RegisterEventHotKey.argtypes = [u32, u32, _HotKeyId, void_p, u32, void_p]
        carbon.UnregisterEventHotKey.argtypes = [void_p]
        carbon.InstallEventHandler.argtypes = [void_p, _Handler, ctypes.c_ulong]
        carbon.InstallEventHandler.argtypes += [void_p, void_p, void_p]
        carbon.GetEventParameter.argtypes = [void_p, u32, u32, void_p]
        carbon.GetEventParameter.argtypes += [ctypes.c_ulong, void_p, void_p]
        kind = _EventType(_KEYBOARD, _PRESSED)
        carbon.InstallEventHandler(
            carbon.GetApplicationEventTarget(), self._handler, 1, ctypes.byref(kind), None, None
        )

    def _pressed(self, _call: int, event: int, _data: int) -> int:
        found = _HotKeyId()
        self._carbon.GetEventParameter(
            event, _PARAM, _TYPE_ID, None, ctypes.sizeof(found), None, ctypes.byref(found)
        )
        if found.signature == _SIGNATURE and (action := self._actions.get(found.id)):
            action()
            return 0
        return -9874  # eventNotHandledErr
