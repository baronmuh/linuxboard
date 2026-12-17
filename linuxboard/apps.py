from __future__ import annotations

import ctypes
import ctypes.util
import os
import subprocess
import time
from pathlib import Path
from typing import Iterable

_X11 = None
_X11_ERROR_HANDLER = None

_XErrorHandlerProto = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


def _ignore_x_error(display, event):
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
    x.XGetAtomName.restype = ctypes.c_char_p
    x.XGetAtomName.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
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
    if os.environ.get("WAYLAND_DISPLAY"):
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


NATIVE_WINDOW_TYPES = {
    "desktop", "dock", "menu", "popup_menu", "dropdown_menu", "toolbar",
    "notification", "combo", "dnd",
}
NATIVE_DESKTOP_CATEGORIES = {
    "settings", "desktopsettings", "system", "screensaver", "lockscreen",
}
_LOCK_CACHE = [0.0, False]
_DESKTOP_INDEX: dict[str, set[str]] = {}
_DESKTOP_INDEX_TS = 0.0


def _atom_name(x, display, atom_id: int) -> str:
    try:
        name = x.XGetAtomName(display, int(atom_id))
        return name.decode("utf-8", "replace") if name else ""
    except Exception:
        return ""


def _window_prop_values(x, display, window: int, prop: str, prop_type: str) -> list[int]:
    atom_prop = x.XInternAtom(display, prop.encode("ascii"), 0)
    atom_type = x.XInternAtom(display, prop_type.encode("ascii"), 0)
    vals = _get_prop(x, display, window, atom_prop, atom_type)
    return [int(v) for v in vals] if vals else []


def _window_pid(x, display, window: int) -> int | None:
    vals = _window_prop_values(x, display, window, "_NET_WM_PID", "CARDINAL")
    return vals[0] if vals else None


def _window_types(x, display, window: int) -> set[str]:
    atom_prop = x.XInternAtom(display, b"_NET_WM_WINDOW_TYPE", 0)
    atom_atom = x.XInternAtom(display, b"ATOM", 0)
    vals = _get_prop(x, display, window, atom_prop, atom_atom)
    if not vals:
        return set()
    out = set()
    for atom_id in vals:
        name = _atom_name(x, display, int(atom_id))
        if name.startswith("_NET_WM_WINDOW_TYPE_"):
            out.add(name[len("_NET_WM_WINDOW_TYPE_"):].lower())
    return out


def _wm_process_pid(x, display) -> int | None:
    root = x.XDefaultRootWindow(display)
    vals = _window_prop_values(x, display, root, "_NET_SUPPORTING_WM_CHECK", "WINDOW")
    if not vals:
        return None
    return _window_pid(x, display, vals[0])


def x11_interface_info(window: int | None = None) -> dict | None:
    if os.environ.get("WAYLAND_DISPLAY"):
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
            vals = _window_prop_values(x, display, root, "_NET_ACTIVE_WINDOW", "WINDOW")
            if vals and vals[0] > 1:
                window = int(vals[0])
            else:
                focus = ctypes.c_ulong()
                revert = ctypes.c_int()
                x.XGetInputFocus(display, ctypes.byref(focus), ctypes.byref(revert))
                window = int(focus.value) if int(focus.value) > 1 else None
        if not window:
            return {"ids": None, "window_types": set(), "shell_process": False}
        names, has_class = _window_app_identifiers(x, display, int(window))
        if not has_class or not names:
            queue = [(int(window), 0)]
            seen = set()
            while queue:
                win, depth = queue.pop(0)
                if win in seen or depth > 3:
                    continue
                seen.add(win)
                for child in _child_windows(x, display, win):
                    if child in seen or child <= 1:
                        continue
                    c_names, c_has = _window_app_identifiers(x, display, child)
                    if c_has and c_names:
                        names = c_names
                        queue = []
                        break
                    if depth + 1 <= 3:
                        queue.append((child, depth + 1))
        types_set = _window_types(x, display, int(window))
        pid = _window_pid(x, display, int(window))
        wm_pid = _wm_process_pid(x, display)
        shell_process = bool(pid is not None and wm_pid is not None and pid == wm_pid)
        return {"ids": ({n.lower() for n in names if n} or None),
                "window_types": types_set, "shell_process": shell_process}
    finally:
        x.XCloseDisplay(display)


def _desktop_categories_index() -> dict[str, set[str]]:
    global _DESKTOP_INDEX, _DESKTOP_INDEX_TS
    now = time.monotonic()
    if _DESKTOP_INDEX and now - _DESKTOP_INDEX_TS < 30.0:
        return _DESKTOP_INDEX
    dirs = []
    home_data = os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))
    dirs.append(Path(home_data) / "applications")
    data_dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    for d in data_dirs:
        if d:
            dirs.append(Path(d) / "applications")
    index: dict[str, set[str]] = {}
    for base in dirs:
        if not base.is_dir():
            continue
        for f in base.glob("*.desktop"):
            try:
                in_entry = False
                cats: set[str] = set()
                keys: set[str] = set()
                stem = f.name[:-8].lower()
                keys.add(stem)
                for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                    line = line.strip()
                    if line.startswith("["):
                        in_entry = line == "[Desktop Entry]"
                        continue
                    if not in_entry or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    if k == "Categories":
                        cats.update(c.strip().lower() for c in v.split(";") if c.strip())
                    elif k in ("StartupWMClass", "X-GNOME-WMClass"):
                        if v.strip():
                            keys.add(v.strip().lower())
                if cats:
                    for k in keys:
                        index.setdefault(k, set()).update(cats)
            except Exception:
                continue
    _DESKTOP_INDEX = index
    _DESKTOP_INDEX_TS = now
    return index


def _desktop_native_categories(ids: Iterable[str] | None) -> set[str]:
    if not ids:
        return set()
    index = _desktop_categories_index()
    cats: set[str] = set()
    for raw in ids:
        ident = str(raw).strip().lower()
        if not ident:
            continue
        cats.update(index.get(ident, set()))
        if ident.endswith(".desktop"):
            cats.update(index.get(ident[:-8], set()))
        cats.update(index.get(ident.replace("_", "-"), set()))
    return cats & NATIVE_DESKTOP_CATEGORIES


def session_is_locked() -> bool:
    now = time.monotonic()
    if now - _LOCK_CACHE[0] < 1.0:
        return bool(_LOCK_CACHE[1])
    locked = False
    try:
        args = ["loginctl", "show-session"]
        args.append(os.environ.get("XDG_SESSION_ID") or "self")
        args.extend(["-p", "LockedHint", "--value"])
        cp = subprocess.run(args, capture_output=True, text=True, timeout=0.8)
        locked = cp.returncode == 0 and cp.stdout.strip().lower() == "yes"
    except Exception:
        locked = False
    _LOCK_CACHE[0] = now
    _LOCK_CACHE[1] = locked
    return locked


def _matches_entries(app_ids: Iterable[str] | None, entries: Iterable[str]) -> bool:
    if app_ids is None:
        return False
    ids = {str(a).lower() for a in app_ids if a}
    for entry in entries:
        entry = str(entry).strip().lower()
        if not entry:
            continue
        for aid in ids:
            if aid == entry or aid.startswith(entry + "-") or aid.startswith(entry + "."):
                return True
    return False


def native_interface_reason(settings: dict, app_ids: Iterable[str] | None,
                            interface: dict | None) -> str | None:
    if not interface:
        return None
    ex = settings.get("exclusions", {})
    reason = interface.get("native_reason")
    if reason == "lock_screen":
        return "lock_screen"
    if not ex.get("native_interfaces", True) or not reason:
        return None
    overrides = ex.get("native_overrides", [])
    if _matches_entries(app_ids, overrides):
        return None
    return reason


def app_excluded(settings: dict, app_ids: Iterable[str] | None,
                 interface: dict | None = None) -> bool:
    if interface:
        if interface.get("locked"):
            return True
        if native_interface_reason(settings, app_ids, interface):
            return True
    ex = settings.get("exclusions", {})
    mode = ex.get("mode", "blacklist")
    configured = [a.strip().lower() for a in ex.get("apps", []) if a and a.strip()]
    if app_ids is None:
        return mode == "whitelist"
    ids = {a.lower() for a in app_ids if a}
    matched = _matches_entries(ids, configured)
    if mode == "whitelist":
        return not matched
    return matched


class FocusedAppMonitor:

    def __init__(self, ttl: float = 0.2):
        self.ttl = ttl
        self._t = 0.0
        self._ids: set[str] | None = None
        self._context: dict = {"ids": None, "locked": False, "native_reason": None}
        self._initialised = False
        self.last_error: str | None = None

    def context(self, force: bool = False) -> dict:
        now = time.monotonic()
        if not force and self._initialised and (now - self._t) < self.ttl:
            return dict(self._context)
        self._t = now
        self._initialised = True
        locked = False
        try:
            locked = session_is_locked()
        except Exception:
            locked = False
        info = None
        try:
            info = x11_interface_info()
        except Exception as exc:
            self.last_error = str(exc)
        ids = info.get("ids") if info else None
        reason = None
        if locked:
            reason = "lock_screen"
        elif info:
            if info.get("shell_process"):
                reason = "desktop_shell"
            elif set(info.get("window_types") or ()) & NATIVE_WINDOW_TYPES:
                reason = "window_type"
            elif _desktop_native_categories(ids):
                reason = "system_interface"
        self._ids = ids
        self._context = {"ids": ids, "locked": bool(locked), "native_reason": reason}
        return dict(self._context)

    def get(self, force: bool = False) -> set[str] | None:
        return self.context(force=force).get("ids")
