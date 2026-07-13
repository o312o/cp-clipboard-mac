#!/usr/bin/env python3
"""CP — Copy Pat clipboard manager for macOS."""

import rumps
from AppKit import (
    NSPasteboard, NSStringPboardType, NSImage,
    NSPasteboardTypePNG, NSPasteboardTypeTIFF,
)
from Foundation import NSData
from Quartz import (
    CGEventCreateKeyboardEvent, CGEventPost,
    CGEventSetFlags, CGEventSourceCreate,
    kCGEventFlagMaskCommand, kCGEventFlagMaskControl,
    kCGHIDEventTap,
    kCGEventSourceStateHIDSystemState,
)

import clipboard_store as store
from hotkey_listener import HotkeyListener, register_hotkey, unregister_hotkey
from history_window import HistoryWindowController
from settings_window import SettingsWindowController

MAX_MENU_ITEMS = 5


def _ax_trusted() -> bool:
    """เช็คว่าแอปมีสิทธิ์ Accessibility จริง (สวิตช์ค้างหลัง rebuild = False)"""
    import ctypes
    try:
        lib = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        lib.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(lib.AXIsProcessTrusted())
    except Exception:
        return False


def _ax_prompt():
    """เด้งกล่องขอสิทธิ์ของระบบ — macOS จะเพิ่ม CP เข้าลิสต์ Accessibility
    แบบผูกกับลายเซ็นปัจจุบันให้เอง (แก้ปัญหาแถวเก่าผูกลายเซ็นเก่า)"""
    try:
        from ApplicationServices import (
            AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt)
        AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
    except Exception:
        pass


# แอปที่ Ctrl+C มีความหมายเดิม (หยุดโปรแกรม) — bridge จะปล่อยผ่านไม่แปลง
_TERMINAL_BUNDLES = {
    "com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable",
    "net.kovidgoyal.kitty", "com.github.wez.wezterm", "org.alacritty",
    "co.zeit.hyper",
}


class MouseBridge:
    """แปลงปุ่ม Ctrl+C / Ctrl+V (เมาส์สไตล์ Windows) → Cmd+C / Cmd+V.

    ทำให้เมาส์ที่มีปุ่ม Copy/Paste ใช้งานได้ทุกแอปบน macOS.
    การส่งคีย์สังเคราะห์ต้องมีสิทธิ์ Accessibility (เหมือน auto-paste).
    """

    def __init__(self):
        self._copy = None
        self._paste = None
        self._resume_timer = None

    def start(self):
        if self._copy is None:
            self._copy = register_hotkey("ctrl+c", self._on_copy)
        if self._paste is None:
            self._paste = register_hotkey("ctrl+v", self._on_paste)

    def stop(self):
        unregister_hotkey(self._copy)
        unregister_hotkey(self._paste)
        self._copy = None
        self._paste = None

    def _on_copy(self):
        # ใน Terminal: Ctrl+C = interrupt — ปล่อยของแท้ผ่านไปแทนการแปลง
        if self._frontmost_is_terminal():
            self._replay_ctrl_key(0x08)
            return
        _post_key(0x08, kCGEventFlagMaskCommand)   # Cmd+C

    def _on_paste(self):
        if self._frontmost_is_terminal():
            self._replay_ctrl_key(0x09)
            return
        _post_key(0x09, kCGEventFlagMaskCommand)   # Cmd+V

    @staticmethod
    def _frontmost_is_terminal():
        try:
            from AppKit import NSWorkspace
            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            return bool(app) and app.bundleIdentifier() in _TERMINAL_BUNDLES
        except Exception:
            return False

    def _replay_ctrl_key(self, keycode):
        """ส่ง Ctrl+key ของแท้: พัก hotkey ชั่วคราวกันดักตัวเอง แล้วลงทะเบียนกลับ"""
        handle = self._copy if keycode == 0x08 else self._paste
        unregister_hotkey(handle)
        if keycode == 0x08:
            self._copy = None
        else:
            self._paste = None
        _post_key(keycode, kCGEventFlagMaskControl)
        t = rumps.Timer(lambda s: (s.stop(), self.start()), 0.25)
        self._resume_timer = t   # keep ref
        t.start()


class CPApp(rumps.App):
    def __init__(self):
        icon = _menubar_icon_path()
        if icon:
            super().__init__("CP", icon=icon, template=True, quit_button=None)
            self.title = None   # โชว์เฉพาะไอคอน SF Symbol
        else:
            super().__init__("CP", quit_button=None)

        # หมายเหตุ: การซ่อนจาก Dock ทำผ่าน LSUIElement=true ใน Info.plist
        # ไม่เรียก NSApp.setActivationPolicy_ ที่นี่เพราะ NSApp ยังไม่ถูกสร้าง
        # ตอน __init__ (rumps สร้าง NSApplication ใน run())

        self._settings = store.load_settings()
        # migrate older hotkey keys → single hotkey
        if "hotkey" not in self._settings:
            self._settings["hotkey"] = self._settings.get("hotkey_popup", "ctrl+shift+v")
        self._settings.pop("hotkey_popup", None)
        self._settings.pop("hotkey_window", None)
        store.save_settings(self._settings)

        self._items = store.load_items()
        self._items = store.purge_expired(self._items, self._settings["expiration_days"])
        store.save_items(self._items)

        self._last_change_count = NSPasteboard.generalPasteboard().changeCount()

        self._suppress_capture = False
        self._paste_queue = []
        self._paste_first = True

        # The single clipboard window
        self._history_ctrl = HistoryWindowController(
            items=self._items,
            on_paste_items=self._paste_items,
            on_delete=self._delete_item,
            get_auto_hide=lambda: self._settings.get("auto_hide", True),
        )

        # Settings window
        self._settings_ctrl = SettingsWindowController(
            settings=self._settings,
            on_save=self._apply_settings,
            on_clear_all=self._clear_all,
        )

        self._rebuild_menu()

        # Clipboard polling — main thread (AppKit-safe)
        self._clip_timer = rumps.Timer(self._poll_clipboard, 0.5)
        self._clip_timer.start()

        # Single global hotkey
        self._hotkey = HotkeyListener(
            combo=self._settings.get("hotkey", "ctrl+shift+v"),
            callback=self._history_ctrl.toggle,
        )
        self._hotkey.start()

        # แปลงปุ่ม Ctrl+C/V ของเมาส์ → Cmd+C/V (เปิด/ปิดได้ในตั้งค่า)
        # ทำงานเฉพาะเมื่อมีสิทธิ์ Accessibility จริง — ไม่งั้นจะ "กลืน" ปุ่มเมาส์
        # โดยส่งต่อไม่ได้ (แย่กว่าไม่ดัก). เช็คซ้ำทุก 5 วิ พอผู้ใช้เปิดสิทธิ์
        # bridge จะติดเองโดยไม่ต้อง restart.
        self._mouse_bridge = MouseBridge()
        self._sync_bridge()
        self._ax_timer = rumps.Timer(self._sync_bridge, 5)
        self._ax_timer.start()
        # ยังไม่มีสิทธิ์ → เด้งกล่องขอสิทธิ์ (ครั้งเดียวต่อการเปิดแอป)
        if not _ax_trusted():
            _ax_prompt()

        # Hourly purge
        self._purge_timer = rumps.Timer(self._hourly_purge, 3600)
        self._purge_timer.start()

    # ------------------------------------------------------------------ #
    # Clipboard polling
    # ------------------------------------------------------------------ #

    def _poll_clipboard(self, _=None):
        pb = NSPasteboard.generalPasteboard()
        count = pb.changeCount()
        if count == self._last_change_count:
            return
        self._last_change_count = count
        # ignore clipboard changes that WE caused while pasting
        if self._suppress_capture:
            return

        text = pb.stringForType_(NSStringPboardType)
        if text and text.strip():
            item = store.make_text_item(text)
            self._items = store.add_item(self._items, item)
            store.save_items(self._items)
            self._history_ctrl.update_items(self._items)
            self._rebuild_menu()
            return

        if self._settings.get("capture_images", True):
            img = NSImage.alloc().initWithPasteboard_(pb)
            if img:
                path = store.save_image_to_store(img)
                if path:
                    item = store.make_image_item(path)
                    self._items = store.add_item(self._items, item)
                    store.save_items(self._items)
                    self._history_ctrl.update_items(self._items)
                    self._rebuild_menu()

    # ------------------------------------------------------------------ #
    # Menu
    # ------------------------------------------------------------------ #

    def _rebuild_menu(self):
        self.menu.clear()

        hk = _disp(self._settings.get("hotkey", "ctrl+shift+v"))
        self.menu.add(rumps.MenuItem(
            f"Open Clipboard  {hk}",
            callback=lambda _: self._history_ctrl.toggle()
        ))
        self.menu.add(rumps.separator)

        if not self._items:
            self.menu.add(rumps.MenuItem("  (no items yet)"))
        else:
            for item in self._items[:MAX_MENU_ITEMS]:
                self.menu.add(self._make_menu_item(item))
            if len(self._items) > MAX_MENU_ITEMS:
                self.menu.add(rumps.MenuItem(
                    f"  … {len(self._items) - MAX_MENU_ITEMS} more",
                    callback=lambda _: self._history_ctrl.show()
                ))

        self.menu.add(rumps.separator)
        self.menu.add(rumps.MenuItem("Settings…", callback=self._open_settings))
        self.menu.add(rumps.MenuItem(
            "Quit CP",
            callback=self._quit
        ))

    @staticmethod
    def _quit(_=None):
        _release_lock()   # NSApp.terminate อาจไม่เรียก atexit — ลบตรงนี้ให้ชัวร์
        rumps.quit_application()

    def _make_menu_item(self, item):
        def on_click(_, i=item):
            self._paste_items([i])

        if item["type"] == "text":
            raw = item.get("text", "").replace("\n", " ").strip()
            label = raw[:45] + ("…" if len(raw) > 45 else "")
            return rumps.MenuItem(f"  {label}", callback=on_click)
        else:
            mi = rumps.MenuItem("  Image", callback=on_click)
            path = item.get("image_path")
            if path:
                try:
                    mi.set_icon(path, dimensions=(28, 28))
                except Exception:
                    pass
            return mi

    # ------------------------------------------------------------------ #
    # Actions
    # ------------------------------------------------------------------ #

    def _sync_bridge(self, _=None):
        ax = _ax_trusted()
        want = self._settings.get("mouse_bridge", True) and ax
        if want:
            self._mouse_bridge.start()
        else:
            self._mouse_bridge.stop()
        # เขียนสถานะให้เครื่องมือภายนอก/onboarding อ่านได้
        try:
            import json as _json
            import os as _os
            with open(_os.path.expanduser("~/.copypath/status.json"), "w") as f:
                _json.dump({"ax": ax, "bridge": want}, f)
        except Exception:
            pass

    def _open_settings(self, _=None):
        self._settings_ctrl._settings = dict(self._settings)
        self._settings_ctrl.show()

    def _paste_items(self, items):
        """Paste one or many items, top → bottom.

        ทำงานบน MAIN THREAD ทั้งหมดผ่าน one-shot timer (ไม่ใช้ background thread
        ไม่ใช้ sleep) เพื่อกัน deadlock กับ clipboard poller ที่อ่าน NSPasteboard
        บน main thread เหมือนกัน — สาเหตุที่เคยทำให้ค้าง (beachball).
        """
        if not items:
            return
        # กันสั่งวางซ้อนตอนคิวเดิมยังวางไม่จบ (timer สองชุดยิงสลับ → เพี้ยน)
        if self._suppress_capture:
            return
        self._suppress_capture = True
        # หยุด poll timer ระหว่างวาง กัน re-entrant อ่าน/เขียน pasteboard พร้อมกัน
        try:
            self._clip_timer.stop()
        except Exception:
            pass
        self._paste_queue = list(items)
        self._paste_first = True
        # หน่วงสั้นๆ ให้หน้าต่างซ่อน + focus กลับไปแอปเป้าหมายก่อน
        self._schedule_paste_tick(0.22)

    def _schedule_paste_tick(self, delay):
        t = rumps.Timer(self._paste_tick, delay)
        self._paste_timer = t  # keep ref
        t.start()

    def _paste_tick(self, sender):
        sender.stop()  # one-shot
        try:
            if not self._paste_queue:
                self._finish_paste()
                return

            # ขึ้นบรรทัดใหม่คั่นระหว่างรายการ (ไม่ใส่ก่อนรายการแรก)
            if not self._paste_first:
                _simulate_return()
            self._paste_first = False

            item = self._paste_queue.pop(0)
            pb = NSPasteboard.generalPasteboard()
            pb.clearContents()
            if item["type"] == "text":
                pb.setString_forType_(item.get("text", ""), NSStringPboardType)
            elif item["type"] == "image":
                path = item.get("image_path")
                if path:
                    # เขียน raw bytes ตรงๆ — ไม่ผ่าน NSImage.writeObjects_
                    # (writeObjects_ หมุน run loop ภายในทำให้ค้างตอนวางรูป)
                    # ใส่ทั้ง PNG + TIFF เพราะบางแอปรับแต่ TIFF
                    data = NSData.dataWithContentsOfFile_(path)
                    if data:
                        pb.declareTypes_owner_(
                            [NSPasteboardTypePNG, NSPasteboardTypeTIFF], None)
                        pb.setData_forType_(data, NSPasteboardTypePNG)
                        img = NSImage.alloc().initWithData_(data)
                        tiff = img.TIFFRepresentation() if img else None
                        if tiff:
                            pb.setData_forType_(tiff, NSPasteboardTypeTIFF)
            _simulate_paste()

            if self._paste_queue:
                self._schedule_paste_tick(0.28)
            else:
                # นัดปิดงานในรอบถัดไป (ให้ Cmd+V รอบสุดท้ายทำงานก่อน)
                self._schedule_paste_finish(0.2)
        except Exception:
            # เกิดอะไรขึ้นก็ตาม ต้องคืน timer poll เสมอ ไม่งั้น monitor ตาย
            self._finish_paste()

    def _schedule_paste_finish(self, delay):
        t = rumps.Timer(self._paste_finish, delay)
        self._paste_finish_timer = t
        t.start()

    def _paste_finish(self, sender):
        sender.stop()
        self._finish_paste()

    def _finish_paste(self):
        # จำ clipboard สุดท้ายไว้ กัน poller เก็บซ้ำ แล้วเปิด poll timer กลับ
        self._last_change_count = NSPasteboard.generalPasteboard().changeCount()
        self._suppress_capture = False
        try:
            self._clip_timer.start()
        except Exception:
            pass

    def _delete_item(self, item_id):
        self._items = store.delete_item(self._items, item_id)
        store.save_items(self._items)
        self._history_ctrl.update_items(self._items)
        self._rebuild_menu()

    def _clear_all(self):
        import os
        for item in self._items:
            if item.get("type") == "image":
                path = item.get("image_path")
                if path and os.path.exists(path):
                    os.remove(path)
        self._items = []
        store.save_items(self._items)
        self._history_ctrl.update_items(self._items)
        self._rebuild_menu()
        rumps.notification("CP", "", "All history cleared")

    def _apply_settings(self, new_settings):
        # validate คีย์ลัดก่อนรับ — combo ที่ parse ไม่ได้จะทำให้คีย์ลัดตายเงียบ
        from hotkey_listener import _parse as _parse_hotkey
        combo = new_settings.get("hotkey", "ctrl+shift+v")
        mods, keycode = _parse_hotkey(combo)
        if keycode is None or mods == 0:
            old = self._settings.get("hotkey", "ctrl+shift+v")
            new_settings["hotkey"] = old
            rumps.notification("CP", "Invalid shortcut",
                f"'{combo}' cannot be used — keeping {_disp(old)}")
        self._settings = new_settings
        store.save_settings(new_settings)
        self._hotkey.update_combo(new_settings["hotkey"])
        self._sync_bridge()
        self._rebuild_menu()
        hk = _disp(new_settings["hotkey"])
        rumps.notification("CP", "Saved",
            f"Shortcut: {hk} | keep {new_settings['expiration_days']} days")

    def _hourly_purge(self, _=None):
        self._settings = store.load_settings()
        self._items = store.purge_expired(self._items, self._settings["expiration_days"])
        store.save_items(self._items)
        self._history_ctrl.update_items(self._items)
        self._rebuild_menu()


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #

def _menubar_icon_path():
    """เรนเดอร์ SF Symbol รูปคลิปบอร์ดเป็น PNG template สำหรับ menu bar."""
    import os
    path = os.path.expanduser("~/.copypath/menubar-icon.png")
    if os.path.exists(path):
        return path
    try:
        from AppKit import (
            NSBitmapImageRep, NSGraphicsContext, NSMakeRect,
            NSCalibratedRGBColorSpace, NSPNGFileType,
            NSImageSymbolConfiguration, NSFontWeightRegular,
        )
        sym = NSImage.imageWithSystemSymbolName_accessibilityDescription_(
            "doc.on.clipboard", None)
        if sym is None:
            return None
        conf = NSImageSymbolConfiguration.configurationWithPointSize_weight_(
            30, NSFontWeightRegular)
        sym = sym.imageWithSymbolConfiguration_(conf) or sym
        size = 36   # 18pt @2x
        rep = NSBitmapImageRep.alloc(
        ).initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
            None, size, size, 8, 4, True, False, NSCalibratedRGBColorSpace, 0, 0)
        ctx = NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.setCurrentContext_(ctx)
        sz = sym.size()
        scale = min((size - 6) / sz.width, (size - 6) / sz.height)
        w, h = sz.width * scale, sz.height * scale
        sym.drawInRect_fromRect_operation_fraction_(
            NSMakeRect((size - w) / 2, (size - h) / 2, w, h),
            NSMakeRect(0, 0, sz.width, sz.height), 2, 1.0)
        NSGraphicsContext.restoreGraphicsState()
        data = rep.representationUsingType_properties_(NSPNGFileType, None)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data.writeToFile_atomically_(path, True)
        return path
    except Exception:
        return None


def _post_key(keycode, flags):
    """ส่งคีย์สังเคราะห์ down+up พร้อม modifier flags ที่กำหนด"""
    src = CGEventSourceCreate(kCGEventSourceStateHIDSystemState)
    d = CGEventCreateKeyboardEvent(src, keycode, True)
    u = CGEventCreateKeyboardEvent(src, keycode, False)
    CGEventSetFlags(d, flags)
    CGEventSetFlags(u, flags)
    CGEventPost(kCGHIDEventTap, d)
    CGEventPost(kCGHIDEventTap, u)


def _simulate_paste():
    _post_key(0x09, kCGEventFlagMaskCommand)


def _simulate_return():
    src = CGEventSourceCreate(kCGEventSourceStateHIDSystemState)
    d = CGEventCreateKeyboardEvent(src, 0x24, True)   # Return key
    u = CGEventCreateKeyboardEvent(src, 0x24, False)
    # เคลียร์ flags — กัน modifier ที่ผู้ใช้ยังกดค้าง (เช่น Ctrl+Shift จากคีย์ลัด)
    # ปนเข้ามาเป็น Ctrl+Shift+Return
    CGEventSetFlags(d, 0)
    CGEventSetFlags(u, 0)
    CGEventPost(kCGHIDEventTap, d)
    CGEventPost(kCGHIDEventTap, u)


def _disp(combo):
    m = {"cmd": "⌘", "shift": "⇧", "ctrl": "⌃", "alt": "⌥"}
    return "".join(m.get(p, p.upper()) for p in combo.split("+"))


_LOCK_PATH = None


def _release_lock():
    import os
    if not _LOCK_PATH:
        return
    try:
        if int(open(_LOCK_PATH).read().strip()) == os.getpid():
            os.remove(_LOCK_PATH)
    except (ValueError, OSError):
        pass


def _pid_is_cp(pid):
    """เช็คว่า PID นี้เป็นโปรเซส CP จริง — กัน PID reuse หลอกว่ายังรันอยู่."""
    import subprocess
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "comm="],
            capture_output=True, text=True, timeout=3,
        ).stdout.strip()
        return out.endswith("/CP") or out == "CP" or "python" in out.lower()
    except Exception:
        # เช็คไม่ได้ → ถือว่าใช่ (ปลอดภัยไว้ก่อน ไม่เปิดซ้อน)
        return True


def _acquire_single_instance():
    """กันไม่ให้ CP เปิดซ้อนกัน (สาเหตุของอาการค้าง/beachball)."""
    import os
    import atexit
    global _LOCK_PATH
    lock = os.path.join(os.path.expanduser("~/.copypath"), "cp.lock")
    _LOCK_PATH = lock
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    if os.path.exists(lock):
        try:
            pid = int(open(lock).read().strip())
        except (ValueError, OSError):
            pid = None
        if pid:
            try:
                os.kill(pid, 0)          # มีโปรเซส PID นี้อยู่
                if _pid_is_cp(pid):      # และเป็น CP จริง → ไม่เปิดซ้อน
                    return False
                # PID reuse (โปรเซสอื่น) → lock เก่า ใช้ต่อได้
            except ProcessLookupError:   # ตายแล้ว → lock เก่า
                pass
            except PermissionError:
                return False
    try:
        with open(lock, "w") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass

    atexit.register(_release_lock)
    return True


if __name__ == "__main__":
    if not _acquire_single_instance():
        import sys
        sys.exit(0)
    CPApp().run()
