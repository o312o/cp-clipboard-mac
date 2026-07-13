"""Settings window — English UI + click-to-record hotkey."""

import objc
from AppKit import (
    NSPanel, NSWindowStyleMaskTitled, NSWindowStyleMaskClosable,
    NSBackingStoreBuffered, NSMakeRect,
    NSApp, NSFloatingWindowLevel,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSTextField, NSButton, NSColor, NSFont, NSView,
    NSBezelStyleRounded, NSPopUpButton, NSOnState, NSOffState,
    NSAlert, NSEvent,
)
from Foundation import NSObject

from hotkey_listener import _KEYCODE

DAYS_OPTIONS = [7, 14, 30, 90]

NSEventMaskKeyDown = 1 << 10
KEY_ESC = 53
KEY_DELETE = 51   # backspace

# NSEvent modifier flags
_FLAG_SHIFT = 1 << 17
_FLAG_CTRL = 1 << 18
_FLAG_ALT = 1 << 19
_FLAG_CMD = 1 << 20

_KEY_BY_CODE = {v: k for k, v in _KEYCODE.items()}

_SYM = {"cmd": "⌘", "shift": "⇧", "ctrl": "⌃", "alt": "⌥"}


def _combo_display(combo):
    parts = combo.split("+")
    return "".join(_SYM.get(p, p.upper()) for p in parts)


class SettingsWindowController:
    def __init__(self, settings, on_save, on_clear_all):
        self._settings = dict(settings)
        self._on_save = on_save
        self._on_clear_all = on_clear_all
        self._window = None
        self._built = False
        # controls
        self._expiry_popup = None
        self._hotkey_btn = None
        self._img_toggle = None
        self._autohide_toggle = None
        self._bridge_toggle = None
        # hotkey recorder state
        self._pending_hotkey = "ctrl+shift+v"
        self._recording = False
        self._rec_monitor = None

    def show(self):
        if not self._built:
            self._build()
        self._load_values()
        self._window.makeKeyAndOrderFront_(None)
        NSApp.activateIgnoringOtherApps_(True)

    def hide(self):
        self._stop_recording(cancel=True)
        if self._window:
            self._window.orderOut_(None)

    def _load_values(self):
        days = self._settings.get("expiration_days", 30)
        idx = DAYS_OPTIONS.index(days) if days in DAYS_OPTIONS else 2
        self._expiry_popup.selectItemAtIndex_(idx)
        self._pending_hotkey = self._settings.get("hotkey", "ctrl+shift+v")
        self._hotkey_btn.setTitle_(_combo_display(self._pending_hotkey))
        state = NSOnState if self._settings.get("capture_images", True) else NSOffState
        self._img_toggle.setState_(state)
        ah = NSOnState if self._settings.get("auto_hide", True) else NSOffState
        self._autohide_toggle.setState_(ah)
        mb = NSOnState if self._settings.get("mouse_bridge", True) else NSOffState
        self._bridge_toggle.setState_(mb)

    # ------------------------------------------------------------------ #
    # Hotkey recorder: คลิกปุ่ม → กดคีย์จริง → ติดทันที
    # ------------------------------------------------------------------ #

    def _start_recording(self):
        if self._recording:
            self._stop_recording(cancel=True)
            return
        self._recording = True
        self._hotkey_btn.setTitle_("Press shortcut…")
        self._rec_monitor = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            NSEventMaskKeyDown, self._on_record_key)

    def _stop_recording(self, cancel=False):
        if self._rec_monitor is not None:
            NSEvent.removeMonitor_(self._rec_monitor)
            self._rec_monitor = None
        self._recording = False
        if self._hotkey_btn:
            self._hotkey_btn.setTitle_(_combo_display(self._pending_hotkey))

    def _on_record_key(self, ev):
        code = ev.keyCode()
        if code == KEY_ESC:               # cancel
            self._stop_recording(cancel=True)
            return None
        if code == KEY_DELETE:            # reset to default
            self._pending_hotkey = "ctrl+shift+v"
            self._stop_recording()
            return None
        # อ่านตัวอักษรจริงก่อน (แม่นกว่า) แล้วค่อย fallback ตาม keycode
        try:
            ch = (ev.charactersIgnoringModifiers() or "").lower()
        except Exception:
            ch = ""
        key = ch if ch in _KEYCODE else _KEY_BY_CODE.get(code)
        flags = int(ev.modifierFlags())
        mods = []
        if flags & _FLAG_CTRL:
            mods.append("ctrl")
        if flags & _FLAG_ALT:
            mods.append("alt")
        if flags & _FLAG_SHIFT:
            mods.append("shift")
        if flags & _FLAG_CMD:
            mods.append("cmd")
        if key is None or not mods:
            # ต้องมี modifier อย่างน้อย 1 ตัว + ปุ่มที่รองรับ — กดต่อได้
            return None
        self._pending_hotkey = "+".join(mods + [key])
        self._stop_recording()
        return None

    # ------------------------------------------------------------------ #
    # Build
    # ------------------------------------------------------------------ #

    def _build(self):
        from AppKit import NSScreen
        scr = NSScreen.mainScreen().frame()
        W, H = 400, 384
        x = (scr.size.width - W) / 2
        y = (scr.size.height - H) / 2

        self._window = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, W, H),
            NSWindowStyleMaskTitled | NSWindowStyleMaskClosable,
            NSBackingStoreBuffered, False,
        )
        self._window.setTitle_("CP Settings")
        self._window.setLevel_(NSFloatingWindowLevel)
        self._window.setReleasedWhenClosed_(False)
        self._window.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces)

        c = self._window.contentView()

        def lbl(text, x, y, w=180, h=20, bold=False, small=False):
            f = NSTextField.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
            f.setStringValue_(text)
            f.setBezeled_(False)
            f.setEditable_(False)
            f.setDrawsBackground_(False)
            if bold:
                f.setFont_(NSFont.boldSystemFontOfSize_(13))
            if small:
                f.setFont_(NSFont.systemFontOfSize_(11))
                f.setTextColor_(NSColor.secondaryLabelColor())
            c.addSubview_(f)
            return f

        def divider(y):
            d = NSView.alloc().initWithFrame_(NSMakeRect(16, y, W - 32, 1))
            d.setWantsLayer_(True)
            d.layer().setBackgroundColor_(NSColor.separatorColor().CGColor())
            c.addSubview_(d)

        # ── Section 1: History ─────────────────────────────────────────
        lbl("📋  History", 16, H - 38, bold=True)

        lbl("Keep items for:", 16, H - 70)
        popup = NSPopUpButton.alloc().initWithFrame_(NSMakeRect(150, H - 74, 130, 26))
        popup.removeAllItems()
        for d in ["7 days", "14 days", "30 days", "90 days"]:
            popup.addItemWithTitle_(d)
        popup.selectItemAtIndex_(2)
        c.addSubview_(popup)
        self._expiry_popup = popup

        img_btn = NSButton.alloc().initWithFrame_(NSMakeRect(16, H - 104, 320, 22))
        img_btn.setButtonType_(3)   # NSSwitchButton
        img_btn.setTitle_("Capture images (uses more disk space)")
        img_btn.setState_(NSOnState)
        c.addSubview_(img_btn)
        self._img_toggle = img_btn

        divider(H - 120)

        # ── Section 2: Shortcut & behavior ─────────────────────────────
        lbl("⌨️  Shortcut", 16, H - 146, bold=True)

        lbl("Open clipboard:", 16, H - 178, w=160)
        proxy = self._proxy()
        hk_btn = NSButton.alloc().initWithFrame_(NSMakeRect(180, H - 184, 160, 28))
        hk_btn.setBezelStyle_(NSBezelStyleRounded)
        hk_btn.setTitle_("⌃⇧V")
        hk_btn.setTarget_(proxy)
        hk_btn.setAction_(objc.selector(proxy.recordHotkey_, signature=b'v@:@'))
        c.addSubview_(hk_btn)
        self._hotkey_btn = hk_btn

        lbl("Click, then press your keys (Esc = cancel, ⌫ = reset)",
            16, H - 210, w=368, small=True)

        ah_btn = NSButton.alloc().initWithFrame_(NSMakeRect(16, H - 242, 360, 22))
        ah_btn.setButtonType_(3)   # NSSwitchButton
        ah_btn.setTitle_("Close window after paste (📌 pin to keep open)")
        ah_btn.setState_(NSOnState)
        c.addSubview_(ah_btn)
        self._autohide_toggle = ah_btn

        mb_btn = NSButton.alloc().initWithFrame_(NSMakeRect(16, H - 272, 368, 22))
        mb_btn.setButtonType_(3)   # NSSwitchButton
        mb_btn.setTitle_("Mouse Ctrl+C / Ctrl+V → Mac copy & paste (Cmd+C/V)")
        mb_btn.setState_(NSOnState)
        c.addSubview_(mb_btn)
        self._bridge_toggle = mb_btn

        divider(H - 294)

        # ── Section 3: Danger zone ─────────────────────────────────────
        lbl("🗑  Data", 16, H - 318, bold=True)

        clear_btn = NSButton.alloc().initWithFrame_(NSMakeRect(16, H - 352, 140, 26))
        clear_btn.setTitle_("Clear all history")
        clear_btn.setBezelStyle_(NSBezelStyleRounded)
        clear_btn.setTarget_(proxy)
        clear_btn.setAction_(objc.selector(proxy.clearAll_, signature=b'v@:@'))
        c.addSubview_(clear_btn)

        save_btn = NSButton.alloc().initWithFrame_(NSMakeRect(W - 116, H - 352, 100, 26))
        save_btn.setTitle_("Save")
        save_btn.setBezelStyle_(NSBezelStyleRounded)
        save_btn.setKeyEquivalent_("\r")
        save_btn.setTarget_(proxy)
        save_btn.setAction_(objc.selector(proxy.save_, signature=b'v@:@'))
        c.addSubview_(save_btn)

        self._built = True

    def _proxy(self):
        if not hasattr(self, "_proxy_obj"):
            self._proxy_obj = _Proxy.alloc().init()
            self._proxy_obj.ctrl = self
        return self._proxy_obj

    def _collect(self):
        idx = self._expiry_popup.indexOfSelectedItem()
        days = DAYS_OPTIONS[idx] if 0 <= idx < len(DAYS_OPTIONS) else 30
        capture = (self._img_toggle.state() == NSOnState)
        auto_hide = (self._autohide_toggle.state() == NSOnState)
        self._settings.update({
            "expiration_days": days,
            "hotkey": self._pending_hotkey or "ctrl+shift+v",
            "capture_images": capture,
            "auto_hide": auto_hide,
            "mouse_bridge": (self._bridge_toggle.state() == NSOnState),
        })
        return dict(self._settings)


class _Proxy(NSObject):
    ctrl = None

    def recordHotkey_(self, sender):
        self.ctrl._start_recording()

    def save_(self, sender):
        s = self.ctrl._collect()
        self.ctrl._on_save(s)
        self.ctrl.hide()

    def clearAll_(self, sender):
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Clear all history?")
        alert.setInformativeText_(
            "All clipboard items will be permanently deleted. "
            "This cannot be undone.")
        alert.addButtonWithTitle_("Delete")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() == 1000:
            self.ctrl._on_clear_all()
