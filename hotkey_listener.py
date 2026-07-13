"""Global hotkeys via Carbon RegisterEventHotKey — รองรับหลายคีย์พร้อมกัน.

ข้อดี: ไม่ต้องขอสิทธิ์ Accessibility (ต่างจาก NSEvent global monitor) —
คีย์ลัดทำงานได้ทันทีหลังติดตั้ง. ถ้า Carbon ใช้ไม่ได้ จะ fallback ไป NSEvent.

ใช้ GetEventDispatcherTarget เสมอ — GetApplicationEventTarget ทำให้ hotkey
ตายหลังหน้าต่างเคยเป็น key window (บั๊กที่เคยเจอ).
"""

import ctypes
import ctypes.util
from ctypes import (
    c_void_p, c_uint32, c_int, c_size_t, byref, Structure, CFUNCTYPE, POINTER,
)

# ------------------------------------------------------------------ #
# Virtual keycodes (US layout) + Carbon modifier masks
# ------------------------------------------------------------------ #

_KEYCODE = {
    "a": 0x00, "s": 0x01, "d": 0x02, "f": 0x03, "h": 0x04, "g": 0x05,
    "z": 0x06, "x": 0x07, "c": 0x08, "v": 0x09, "b": 0x0B, "q": 0x0C,
    "w": 0x0D, "e": 0x0E, "r": 0x0F, "y": 0x10, "t": 0x11,
    "1": 0x12, "2": 0x13, "3": 0x14, "4": 0x15, "6": 0x16, "5": 0x17,
    "=": 0x18, "9": 0x19, "7": 0x1A, "-": 0x1B, "8": 0x1C, "0": 0x1D,
    "]": 0x1E, "o": 0x1F, "u": 0x20, "[": 0x21, "i": 0x22, "p": 0x23,
    "l": 0x25, "j": 0x26, "k": 0x28, ";": 0x29, "/": 0x2C, "n": 0x2D,
    "m": 0x2E, ".": 0x2F, "tab": 0x30, "space": 0x31, "return": 0x24,
}

# Carbon modifier masks (cmdKey, shiftKey, optionKey, controlKey)
_CMD = 0x0100
_SHIFT = 0x0200
_OPT = 0x0800
_CTRL = 0x1000

_MODMASK = {
    "cmd": _CMD, "command": _CMD, "⌘": _CMD,
    "shift": _SHIFT, "⇧": _SHIFT,
    "ctrl": _CTRL, "control": _CTRL, "⌃": _CTRL,
    "alt": _OPT, "option": _OPT, "opt": _OPT, "⌥": _OPT,
}


def _parse(combo: str):
    mods = 0
    keycode = None
    for part in combo.lower().split("+"):
        part = part.strip()
        if part in _MODMASK:
            mods |= _MODMASK[part]
        elif part in _KEYCODE:
            keycode = _KEYCODE[part]
    return mods, keycode


# ------------------------------------------------------------------ #
# Carbon bindings
# ------------------------------------------------------------------ #

class _EventTypeSpec(Structure):
    _fields_ = [("eventClass", c_uint32), ("eventKind", c_uint32)]


class _EventHotKeyID(Structure):
    _fields_ = [("signature", c_uint32), ("id", c_uint32)]


_kEventClassKeyboard = 0x6B657962   # 'keyb'
_kEventHotKeyPressed = 6
_kEventParamDirectObject = 0x2D2D2D2D   # '----'
_typeEventHotKeyID = 0x686B6964         # 'hkid'
_SIGNATURE = 0x43504B59                 # 'CPKY'
_noErr = 0

_HANDLER_FUNC = CFUNCTYPE(c_int, c_void_p, c_void_p, c_void_p)


def _load_carbon():
    path = ctypes.util.find_library("Carbon")
    if not path:
        return None
    carbon = ctypes.CDLL(path)
    carbon.GetEventDispatcherTarget.restype = c_void_p
    carbon.RegisterEventHotKey.restype = c_int
    carbon.RegisterEventHotKey.argtypes = [
        c_uint32, c_uint32, _EventHotKeyID, c_void_p, c_uint32, POINTER(c_void_p)
    ]
    carbon.UnregisterEventHotKey.restype = c_int
    carbon.UnregisterEventHotKey.argtypes = [c_void_p]
    carbon.InstallEventHandler.restype = c_int
    carbon.InstallEventHandler.argtypes = [
        c_void_p, _HANDLER_FUNC, c_uint32, POINTER(_EventTypeSpec),
        c_void_p, c_void_p,
    ]
    carbon.GetEventParameter.restype = c_int
    carbon.GetEventParameter.argtypes = [
        c_void_p, c_uint32, c_uint32, c_void_p, c_size_t, c_void_p, c_void_p,
    ]
    return carbon


_carbon = None
try:
    _carbon = _load_carbon()
except Exception:
    _carbon = None


# ------------------------------------------------------------------ #
# Registry: hotkey id → callback (handler เดียว dispatch ตาม id)
# ------------------------------------------------------------------ #

_registry = {}          # id (int) → callback
_next_id = 1
_handler_keep = None    # กัน CFUNCTYPE โดน GC
_handler_installed = False


def _dispatch(next_handler, event, user_data):
    try:
        hk = _EventHotKeyID()
        _carbon.GetEventParameter(
            event, _kEventParamDirectObject, _typeEventHotKeyID,
            None, ctypes.sizeof(hk), None, byref(hk))
        cb = _registry.get(hk.id)
        if cb is not None:
            cb()
    except Exception:
        pass
    return _noErr


def _ensure_handler() -> bool:
    global _handler_installed, _handler_keep
    if _carbon is None:
        return False
    if _handler_installed:
        return True
    try:
        _handler_keep = _HANDLER_FUNC(_dispatch)
        spec = _EventTypeSpec(_kEventClassKeyboard, _kEventHotKeyPressed)
        target = _carbon.GetEventDispatcherTarget()
        _carbon.InstallEventHandler(
            target, _handler_keep, 1, byref(spec), None, None)
        _handler_installed = True
        return True
    except Exception:
        return False


class HotkeyHandle:
    """ตัวแทน hotkey หนึ่งตัว — เก็บไว้เพื่อ unregister ทีหลัง"""
    def __init__(self, hk_id, ref, combo):
        self.id = hk_id
        self.ref = ref
        self.combo = combo


def register_hotkey(combo: str, callback):
    """ลงทะเบียน hotkey ใหม่ — คืน HotkeyHandle หรือ None ถ้าไม่สำเร็จ"""
    global _next_id
    if not _ensure_handler():
        return None
    mods, keycode = _parse(combo)
    if keycode is None or mods == 0:
        return None
    try:
        hk_id = _next_id
        _next_id += 1
        ref = c_void_p()
        target = _carbon.GetEventDispatcherTarget()
        status = _carbon.RegisterEventHotKey(
            keycode, mods, _EventHotKeyID(_SIGNATURE, hk_id),
            target, 0, byref(ref))
        if status != _noErr:
            return None
        _registry[hk_id] = callback
        return HotkeyHandle(hk_id, ref, combo)
    except Exception:
        return None


def unregister_hotkey(handle):
    if handle is None or _carbon is None:
        return
    try:
        _registry.pop(handle.id, None)
        if handle.ref:
            _carbon.UnregisterEventHotKey(handle.ref)
            handle.ref = None
    except Exception:
        pass


# ------------------------------------------------------------------ #
# Public listener สำหรับคีย์ลัดหลัก — Carbon primary, NSEvent fallback
# ------------------------------------------------------------------ #

class HotkeyListener:
    def __init__(self, combo: str, callback):
        self._callback = callback
        self._combo = combo
        self._handle = None
        self._fallback = None

    def start(self):
        self._handle = register_hotkey(self._combo, self._callback)
        if self._handle is not None:
            return
        # fallback (ต้องมี Accessibility)
        self._fallback = _NSEventHotkey(self._combo, self._callback)
        self._fallback.start()

    def update_combo(self, combo: str):
        self._combo = combo
        if self._fallback is not None:
            self._fallback.update_combo(combo)
            return
        unregister_hotkey(self._handle)
        self._handle = register_hotkey(combo, self._callback)

    def stop(self):
        if self._fallback is not None:
            self._fallback.stop()
        unregister_hotkey(self._handle)
        self._handle = None


# ------------------------------------------------------------------ #
# NSEvent fallback (needs Accessibility) — used only if Carbon fails
# ------------------------------------------------------------------ #

class _NSEventHotkey:
    def __init__(self, combo, callback):
        from AppKit import NSEvent  # noqa
        self._callback = callback
        self._mods, self._keycode = self._parse_ns(combo)
        self._gmon = None
        self._lmon = None

    @staticmethod
    def _parse_ns(combo):
        FLAG = {"shift": 1 << 17, "ctrl": 1 << 18, "control": 1 << 18,
                "alt": 1 << 19, "option": 1 << 19, "cmd": 1 << 20,
                "command": 1 << 20}
        mods = 0
        kc = None
        for p in combo.lower().split("+"):
            p = p.strip()
            if p in FLAG:
                mods |= FLAG[p]
            elif p in _KEYCODE:
                kc = _KEYCODE[p]
        return mods, kc

    def start(self):
        from AppKit import NSEvent
        MASK = 1 << 10  # NSEventMaskKeyDown
        self._gmon = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            MASK, self._g)
        self._lmon = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            MASK, self._l)

    def _match(self, ev):
        if self._keycode is None:
            return False
        flags = int(ev.modifierFlags()) & 0x001E0000
        return flags == self._mods and ev.keyCode() == self._keycode

    def _g(self, ev):
        if self._match(ev):
            self._callback()

    def _l(self, ev):
        if self._match(ev):
            self._callback()
            return None
        return ev

    def update_combo(self, combo):
        self._mods, self._keycode = self._parse_ns(combo)

    def stop(self):
        from AppKit import NSEvent
        if self._gmon:
            NSEvent.removeMonitor_(self._gmon)
        if self._lmon:
            NSEvent.removeMonitor_(self._lmon)
