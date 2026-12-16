"""Focused-application detection for per-app exclusions.

On X11 the active window and its WM_CLASS / process name are available through
plain Xlib, so exclusions work without any extra dependency.  Wayland does not
let an input method see the focused application through a portable protocol;
there we return None and the assistant relies on IBus content-type hints
(password fields, terminals) for its safety exclusions.  Whitelist mode is
strict: if the focused application cannot be identified, assistance stays off.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import time
from pathlib import Path
from typing import Iterable

_X11 = None
_X11_ERROR_HANDLER = None

_XErrorHandlerProto = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


def _ignore_x_error(display, event):
    # Xlib's default handler terminates the process on BadWindow/BadAtom (for
    # example when the focused window disappears between two queries).  An IME
    # must never die because of a transient window-manager state, so return
    # "handled" for every X error raised by our own ctypes queries.
    return 0


class _XClassHint(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_void_p), ("res_class", ctypes.c_void_p)]


def _load_x11():
    global _X11
    if _X11 is not None:
        return _X11
    name = ctypes.util.find_library("X11")
    if not name:
        _X11 = False
        return _X11
    try:
        x = ctypes.CDLL(name)
    except OSError:
        _X11 = False
        return _X11
    global _X11_ERROR_HANDLER
    _X11_ERROR_HANDLER = _XErrorHandlerProto(_ignore_x_error)
    x.XSetErrorHandler.restype = ctypes.c_void_p
    x.XSetErrorHandler.argtypes = [_XErrorHandlerProto]
    x.XSetErrorHandler(_X11_ERROR_HANDLER)
    x.XOpenDisplay.restype = ctypes.c_void_p
    x.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x.XDefaultRootWindow.restype = ctypes.c_ulong
    x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x.XInternAtom.restype = ctypes.c_ulong
    x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    x.XGetWindowProperty.restype = ctypes.c_int
    x.XGetWindowProperty.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
        ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
    x.XFree.argtypes = [ctypes.c_void_p]
    x.XFree.restype = ctypes.c_int
    x.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
    x.XGetInputFocus.restype = ctypes.c_int
    x.XGetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_XClassHint)]
    x.XGetClassHint.restype = ctypes.c_int
    x.XQueryTree.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
        ctypes.POINTER(ctypes.c_uint),
    ]
    x.XQueryTree.restype = ctypes.c_int
    _X11 = x
    return x


def _get_prop(x, display, window, atom, prop_type, length=256):
    actual_type = ctypes.c_ulong()
    actual_format = ctypes.c_int()
    nitems = ctypes.c_ulong()
    bytes_after = ctypes.c_ulong()
    data = ctypes.c_void_p()
    status = x.XGetWindowProperty(display, window, atom, 0, length, 0, prop_type,
                                  ctypes.byref(actual_type), ctypes.byref(actual_format),
                                  ctypes.byref(nitems), ctypes.byref(bytes_after), ctypes.byref(data))
    if status != 0 or not data.value:
        return None
    try:
        if actual_format.value == 32:
            arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
            return [arr[i] for i in range(nitems.value)]
        if actual_format.value == 8:
            return ctypes.string_at(data, nitems.value)
        return None
    finally:
        x.XFree(data)


def x11_active_window() -> int | None:
    x = _load_x11()
    if not x:
        return None
    display = x.XOpenDisplay(None)
    if not display:
        return None
    try:
        root = x.XDefaultRootWindow(display)
        atom_active = x.XInternAtom(display, b"_NET_ACTIVE_WINDOW", 0)
        atom_window = x.XInternAtom(display, b"WINDOW", 0)
        vals = _get_prop(x, display, root, atom_active, atom_window)
        win = None
        if vals:
            win = int(vals[0])
        if not win:
            focus = ctypes.c_ulong()
            revert = ctypes.c_int()
            x.XGetInputFocus(display, ctypes.byref(focus), ctypes.byref(revert))
            win = int(focus.value)
        return win or None
    finally:
        x.XCloseDisplay(display)


def _window_app_identifiers(x, display, window: int) -> tuple[set[str], bool]:
    """Class-hint, process and GTK application identifiers of one X11 window."""
    names: set[str] = set()
    hint = _XClassHint()
    has_class = False
    if x.XGetClassHint(display, window, ctypes.byref(hint)):
        has_class = True
        if hint.res_name:
            names.add(ctypes.string_at(hint.res_name).decode("utf-8", "replace").lower())
            x.XFree(hint.res_name)
        if hint.res_class:
            names.add(ctypes.string_at(hint.res_class).decode("utf-8", "replace").lower())
            x.XFree(hint.res_class)
    atom_pid = x.XInternAtom(display, b"_NET_WM_PID", 0)
    atom_card = x.XInternAtom(display, b"CARDINAL", 0)
    vals = _get_prop(x, display, window, atom_pid, atom_card, 1)
    if vals:
        pid = int(vals[0])
        try:
            names.add(Path(f"/proc/{pid}/comm").read_text().strip().lower())
            names.add(Path(f"/proc/{pid}/exe").resolve().name.lower())
        except Exception:
            pass
    # GTK applications publish their application ID on their window; it is
    # the most reliable identifier for per-app rules (org.gnome.Nautilus…).
    try:
        atom_app = x.XInternAtom(display, b"_GTK_APPLICATION_ID", 0)
        atom_utf8 = x.XInternAtom(display, b"UTF8_STRING", 0)
        v = _get_prop(x, display, window, atom_app, atom_utf8, 256)
        if isinstance(v, (bytes, bytearray)) and v:
            names.add(v.decode("utf-8", "replace").strip("\x00").lower())
    except Exception:
        pass
    return {n for n in names if n}, has_class


def _child_windows(x, display, window: int) -> list[int]:
    root = ctypes.c_ulong()
    parent = ctypes.c_ulong()
    children = ctypes.POINTER(ctypes.c_ulong)()
    nchildren = ctypes.c_uint()
    if not x.XQueryTree(display, window, ctypes.byref(root), ctypes.byref(parent),
                        ctypes.byref(children), ctypes.byref(nchildren)):
        return []
    out = []
    try:
        for i in range(int(nchildren.value)):
            out.append(int(children[i]))
    finally:
        if children:
            x.XFree(children)
    return out


def x11_window_apps(window: int | None = None) -> set[str] | None:
    """Return identifiers of the focused X11 window's application."""
    if os.environ.get("WAYLAND_DISPLAY"):
        # Native Wayland clients are invisible to Xlib; XWayland only exposes
        # X11 windows, which is not sufficient for a reliable answer.
        return None
    x = _load_x11()
    if not x:
        return None
    display = x.XOpenDisplay(None)
    if not display:
        return None
    try:
        if window is None:
            root = x.XDefaultRootWindow(display)
            atom_active = x.XInternAtom(display, b"_NET_ACTIVE_WINDOW", 0)
            atom_window = x.XInternAtom(display, b"WINDOW", 0)
            vals = _get_prop(x, display, root, atom_active, atom_window)
            window = int(vals[0]) if vals else 0
            if not window:
                focus = ctypes.c_ulong()
                revert = ctypes.c_int()
                x.XGetInputFocus(display, ctypes.byref(focus), ctypes.byref(revert))
                window = int(focus.value)
        if not window or window <= 1:
            return None
        names, has_class = _window_app_identifiers(x, display, window)
        if has_class and names:
            return names
        # The focused window may be a window-manager frame rather than the
        # client window (non-EWMH WMs / fallback focus path).  Descend briefly
        # to find the client window carrying WM_CLASS.
        queue = [(int(window), 0)]
        seen = set()
        fallback = names
        while queue:
            win, depth = queue.pop(0)
            if win in seen or depth > 3:
                continue
            seen.add(win)
            for child in _child_windows(x, display, win):
                if child in seen or child <= 1:
                    continue
                c_names, c_has_class = _window_app_identifiers(x, display, child)
                if c_has_class and c_names:
                    return c_names
                if depth + 1 <= 3:
                    queue.append((child, depth + 1))
        return fallback or None
    finally:
        x.XCloseDisplay(display)


def app_excluded(settings: dict, app_ids: Iterable[str] | None) -> bool:
    ex = settings.get("exclusions", {})
    mode = ex.get("mode", "blacklist")
    configured = [a.strip().lower() for a in ex.get("apps", []) if a and a.strip()]
    if app_ids is None:
        # Unknown focused application: whitelist mode must fail closed.
        return mode == "whitelist"
    ids = {a.lower() for a in app_ids if a}
    matched = False
    for entry in configured:
        for aid in ids:
            if aid == entry or aid.startswith(entry + "-") or aid.startswith(entry + "."):
                matched = True
                break
        if matched:
            break
    if mode == "whitelist":
        return not matched
    return matched


class FocusedAppMonitor:
    """Cached focused-app lookup used by the IME key path."""

    def __init__(self, ttl: float = 0.2):
        self.ttl = ttl
        self._t = 0.0
        self._ids: set[str] | None = None
        self._initialised = False
        self.last_error: str | None = None

    def get(self, force: bool = False) -> set[str] | None:
        now = time.monotonic()
        if not force and self._initialised and (now - self._t) < self.ttl:
            return self._ids
        self._t = now
        self._initialised = True
        try:
            self._ids = x11_window_apps()
        except Exception as exc:  # never let app detection break typing
            self._ids = None
            self.last_error = str(exc)
        return self._ids
