"""Win+V style picker — frosted-glass borderless card, no focus stealing.

- NSVisualEffectView (เบลอแบบ Spotlight/Raycast) + มุมโค้ง ไร้แถบ title
- ปุ่มหมุด 📌: ปักแล้วหน้าต่างค้างไว้ วาง/คลิกข้างนอกไม่ปิด
- Esc ปิด, ลูกศรเลือก, Enter วาง
- แถวรายการ: ไอคอนแยกชนิด (ลิงก์/ข้อความ/รูป) + เวลา "X นาทีที่แล้ว"
"""

import objc
from datetime import datetime
from AppKit import (
    NSPanel, NSWindowStyleMaskBorderless, NSWindowStyleMaskNonactivatingPanel,
    NSBackingStoreBuffered, NSMakeRect, NSMakePoint,
    NSEvent, NSScreen,
    NSPopUpMenuWindowLevel,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSTableView, NSScrollView, NSTextField, NSButton, NSImageView,
    NSColor, NSFont, NSImage, NSView,
    NSTableViewSelectionHighlightStyleRegular,
    NSTableColumn, NSSearchField,
    NSTextAlignmentLeft, NSTextAlignmentCenter, NSLineBreakByTruncatingTail,
    NSVisualEffectView,
    NSBezelStyleRounded,
    NSFontWeightSemibold, NSFontWeightMedium,
)
from Foundation import NSObject

try:
    from AppKit import NSImageScaleProportionallyUpOrDown as IMG_SCALE
except Exception:
    IMG_SCALE = 3

# NSVisualEffectView constants (เผื่อ import ตรงๆ ไม่ได้ในบางเวอร์ชัน)
MATERIAL_MENU = 5            # NSVisualEffectMaterialMenu
BLEND_BEHIND_WINDOW = 0
STATE_ACTIVE = 1

NSEventMaskLeftMouseDown = 1 << 1
NSEventMaskRightMouseDown = 1 << 3
NSEventMaskKeyDown = 1 << 10

KEY_ESC = 53
KEY_RETURN = 36

WINDOW_W = 380
WINDOW_H = 480
ROW_H = 54
THUMB = 40
CORNER = 14


def _time_ago(iso_str):
    try:
        dt = datetime.fromisoformat(iso_str)
    except (ValueError, TypeError):
        return ""
    sec = (datetime.now() - dt).total_seconds()
    if sec < 60:
        return "just now"
    if sec < 3600:
        return f"{int(sec // 60)}m ago"
    if sec < 86400:
        return f"{int(sec // 3600)}h ago"
    if sec < 86400 * 7:
        return f"{int(sec // 86400)}d ago"
    return dt.strftime("%-d/%-m/%y")


class _CPPanel(NSPanel):
    """Borderless panel ปกติเป็น key window ไม่ได้ — override ให้พิมพ์ค้นหาได้"""
    def canBecomeKeyWindow(self):
        return True


class _FMButton(NSButton):
    """รับคลิกแรกแม้หน้าต่างยังไม่เป็น key (ไม่งั้นคลิกแรกโดนกินเฉยๆ)"""
    def acceptsFirstMouse_(self, event):
        return True


class HistoryWindowController:
    def __init__(self, items, on_paste_items, on_delete, get_auto_hide=None):
        self._items = list(items)
        self._filtered = list(items)
        self._on_paste_items = on_paste_items
        self._on_delete = on_delete
        self._get_auto_hide = get_auto_hide or (lambda: True)
        self._search_text = ""
        self._window = None
        self._table = None
        self._ds = None
        self._count_label = None
        self._paste_btn = None
        self._pin_btn = None
        self._empty_box = None
        self._empty_label = None
        self._built = False
        self._dismiss_monitor = None
        self._key_monitor = None
        self._pinned = False
        self._shown_once = False

    # ------------------------------------------------------------------ #
    # Public
    # ------------------------------------------------------------------ #

    def update_items(self, items):
        self._items = list(items)
        self._apply_filter()
        if self._count_label:
            self._count_label.setStringValue_(f"{len(self._items)} items")

    def toggle(self):
        if self._window and self._window.isVisible():
            self.hide()
        else:
            self.show()

    def show(self):
        if not self._built:
            self._build()
        self._apply_filter()
        if self._table:
            self._table.deselectAll_(None)
            if len(self._filtered):
                self._table.scrollRowToVisible_(0)
        # ปักหมุดอยู่ → คงตำแหน่งเดิม, ไม่ปัก → โผล่ตรงเมาส์
        if not (self._pinned and self._shown_once):
            self._position_at_mouse()
        self._shown_once = True
        self._window.orderFrontRegardless()
        if self._table:
            self._window.makeFirstResponder_(self._table)
        self._install_monitors()

    def hide(self):
        self._remove_monitors()
        if self._window:
            self._window.orderOut_(None)

    def _should_hide_after_paste(self):
        if self._pinned:
            return False
        return bool(self._get_auto_hide())

    # ------------------------------------------------------------------ #
    # Positioning
    # ------------------------------------------------------------------ #

    def _position_at_mouse(self):
        loc = NSEvent.mouseLocation()
        screen = NSScreen.mainScreen()
        for s in NSScreen.screens():
            f = s.frame()
            if (f.origin.x <= loc.x <= f.origin.x + f.size.width and
                    f.origin.y <= loc.y <= f.origin.y + f.size.height):
                screen = s
                break
        vf = screen.visibleFrame()
        x = loc.x
        y = loc.y - WINDOW_H
        x = max(vf.origin.x, min(x, vf.origin.x + vf.size.width - WINDOW_W))
        y = max(vf.origin.y, min(y, vf.origin.y + vf.size.height - WINDOW_H))
        self._window.setFrameOrigin_(NSMakePoint(x, y))

    # ------------------------------------------------------------------ #
    # Event monitors: คลิกข้างนอกปิด (ถ้าไม่ปัก) + Esc/Enter
    # ------------------------------------------------------------------ #

    def _install_monitors(self):
        if self._dismiss_monitor is None:
            mask = NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown
            self._dismiss_monitor = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
                mask, self._on_outside_click
            )
        if self._key_monitor is None:
            self._key_monitor = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
                NSEventMaskKeyDown, self._on_key
            )

    def _remove_monitors(self):
        if self._dismiss_monitor is not None:
            NSEvent.removeMonitor_(self._dismiss_monitor)
            self._dismiss_monitor = None
        if self._key_monitor is not None:
            NSEvent.removeMonitor_(self._key_monitor)
            self._key_monitor = None

    def _on_outside_click(self, ev):
        if not self._pinned:
            self.hide()

    def _on_key(self, ev):
        if ev.window() is not self._window:
            return ev
        code = ev.keyCode()
        if code == KEY_ESC:
            self.hide()
            return None
        if code == KEY_RETURN:
            self._ds.pasteSelected_(None)
            return None
        return ev

    # ------------------------------------------------------------------ #
    # Filter
    # ------------------------------------------------------------------ #

    def _apply_filter(self):
        q = self._search_text.lower().strip()
        if not q:
            self._filtered = list(self._items)
        else:
            self._filtered = [
                i for i in self._items
                if i.get("type") == "text" and q in i.get("text", "").lower()
            ]
        if self._table:
            self._table.reloadData()
        if self._empty_box:
            self._empty_box.setHidden_(bool(self._filtered))
            if not self._filtered:
                msg = ("No matches" if q
                       else "No history yet — copy something!")
                self._empty_label.setStringValue_(msg)
        self._update_paste_btn()

    def _update_paste_btn(self):
        if not self._paste_btn:
            return
        n = self._table.selectedRowIndexes().count() if self._table else 0
        self._paste_btn.setTitle_(f"Paste {n} items" if n > 1 else "Paste ↩")

    # ------------------------------------------------------------------ #
    # Pin
    # ------------------------------------------------------------------ #

    def _toggle_pin(self):
        self._pinned = not self._pinned
        self._sync_pin_btn()

    def _sync_pin_btn(self):
        if not self._pin_btn:
            return
        img = _symbol("pin.fill" if self._pinned else "pin")
        if img:
            self._pin_btn.setImage_(img)
        try:
            self._pin_btn.setContentTintColor_(
                NSColor.controlAccentColor() if self._pinned
                else NSColor.secondaryLabelColor())
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # Build
    # ------------------------------------------------------------------ #

    def _build(self):
        style = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        self._window = _CPPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, WINDOW_W, WINDOW_H),
            style, NSBackingStoreBuffered, False,
        )
        self._window.setLevel_(NSPopUpMenuWindowLevel)
        self._window.setFloatingPanel_(True)
        self._window.setBecomesKeyOnlyIfNeeded_(True)
        self._window.setHidesOnDeactivate_(False)
        self._window.setReleasedWhenClosed_(False)
        self._window.setOpaque_(False)
        self._window.setBackgroundColor_(NSColor.clearColor())
        self._window.setHasShadow_(True)
        self._window.setMovableByWindowBackground_(True)
        self._window.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces |
            NSWindowCollectionBehaviorFullScreenAuxiliary
        )

        cw, ch = WINDOW_W, WINDOW_H

        # ---- การ์ดเบลอ frosted glass มุมโค้ง ----
        card = NSVisualEffectView.alloc().initWithFrame_(NSMakeRect(0, 0, cw, ch))
        try:
            card.setMaterial_(MATERIAL_MENU)
            card.setBlendingMode_(BLEND_BEHIND_WINDOW)
            card.setState_(STATE_ACTIVE)
        except Exception:
            pass
        card.setWantsLayer_(True)
        card.layer().setCornerRadius_(CORNER)
        card.layer().setMasksToBounds_(True)
        card.layer().setBorderWidth_(1.0)
        card.layer().setBorderColor_(
            NSColor.separatorColor().colorWithAlphaComponent_(0.5).CGColor())
        self._window.setContentView_(card)
        content = card

        # ---- header: ชื่อ + ปุ่มหมุด ----
        title = NSTextField.alloc().initWithFrame_(NSMakeRect(16, ch - 32, 200, 20))
        title.setBezeled_(False); title.setEditable_(False)
        title.setDrawsBackground_(False)
        title.setStringValue_("Clipboard")
        title.setFont_(NSFont.systemFontOfSize_weight_(13, NSFontWeightSemibold))
        title.setTextColor_(NSColor.labelColor())
        content.addSubview_(title)

        proxy = self._proxy()

        pin = _FMButton.alloc().initWithFrame_(NSMakeRect(cw - 40, ch - 36, 28, 28))
        pin.setBordered_(False)
        pin.setButtonType_(0)
        pin.setTarget_(proxy)
        pin.setAction_(objc.selector(proxy.togglePin_, signature=b'v@:@'))
        pin.setToolTip_("Pin — keep window open")
        self._pin_btn = pin
        content.addSubview_(pin)
        self._sync_pin_btn()

        # ---- search ----
        sf = NSSearchField.alloc().initWithFrame_(NSMakeRect(14, ch - 72, cw - 28, 30))
        sf.setPlaceholderString_("Search…")
        self._search_proxy = _SearchProxy.alloc().init()
        self._search_proxy.controller = self
        sf.setTarget_(self._search_proxy)
        sf.setAction_(objc.selector(self._search_proxy.searchChanged_, signature=b'v@:@'))
        content.addSubview_(sf)

        # ---- table ----
        list_y = 46
        list_h = ch - 80 - list_y
        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, list_y, cw, list_h))
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setBorderType_(0)
        scroll.setDrawsBackground_(False)

        table = NSTableView.alloc().initWithFrame_(NSMakeRect(0, 0, cw, list_h))
        table.setRowHeight_(ROW_H)
        table.setHeaderView_(None)
        table.setGridStyleMask_(0)
        table.setAllowsMultipleSelection_(True)
        table.setSelectionHighlightStyle_(NSTableViewSelectionHighlightStyleRegular)
        table.setBackgroundColor_(NSColor.clearColor())
        try:
            table.setStyle_(4)   # NSTableViewStylePlain
        except Exception:
            pass

        col = NSTableColumn.alloc().initWithIdentifier_("item")
        col.setWidth_(cw)
        table.addTableColumn_(col)

        self._ds = _DataSource.alloc().init()
        self._ds.controller = self
        table.setDataSource_(self._ds)
        table.setDelegate_(self._ds)
        table.setTarget_(self._ds)
        table.setDoubleAction_(objc.selector(self._ds.doubleClick_, signature=b'v@:@'))
        self._table = table

        scroll.setDocumentView_(table)
        content.addSubview_(scroll)

        # ---- empty state ----
        box = NSView.alloc().initWithFrame_(NSMakeRect(0, list_y, cw, list_h))
        icon = NSImageView.alloc().initWithFrame_(
            NSMakeRect((cw - 44) / 2, list_h / 2 + 4, 44, 44))
        sym = _symbol("clipboard")
        if sym:
            icon.setImage_(sym)
            try:
                icon.setContentTintColor_(NSColor.tertiaryLabelColor())
            except Exception:
                pass
        icon.setImageScaling_(IMG_SCALE)
        box.addSubview_(icon)
        lbl = NSTextField.alloc().initWithFrame_(
            NSMakeRect(20, list_h / 2 - 28, cw - 40, 20))
        lbl.setBezeled_(False); lbl.setEditable_(False); lbl.setDrawsBackground_(False)
        lbl.setAlignment_(NSTextAlignmentCenter)
        lbl.setFont_(NSFont.systemFontOfSize_(12))
        lbl.setTextColor_(NSColor.secondaryLabelColor())
        self._empty_label = lbl
        box.addSubview_(lbl)
        box.setHidden_(True)
        self._empty_box = box
        content.addSubview_(box)

        # ---- bottom bar ----
        sep = NSView.alloc().initWithFrame_(NSMakeRect(0, 44, cw, 1))
        sep.setWantsLayer_(True)
        sep.layer().setBackgroundColor_(
            NSColor.separatorColor().colorWithAlphaComponent_(0.5).CGColor())
        content.addSubview_(sep)

        count = NSTextField.alloc().initWithFrame_(NSMakeRect(16, 13, 120, 18))
        count.setBezeled_(False); count.setEditable_(False)
        count.setDrawsBackground_(False)
        count.setTextColor_(NSColor.secondaryLabelColor())
        count.setFont_(NSFont.systemFontOfSize_(11))
        count.setStringValue_(f"{len(self._items)} items")
        self._count_label = count
        content.addSubview_(count)

        del_btn = _FMButton.alloc().initWithFrame_(NSMakeRect(cw - 224, 9, 90, 26))
        del_btn.setTitle_("Delete")
        del_btn.setBezelStyle_(NSBezelStyleRounded)
        del_btn.setFont_(NSFont.systemFontOfSize_(12))
        del_btn.setTarget_(self._ds)
        del_btn.setAction_(objc.selector(self._ds.deleteSelected_, signature=b'v@:@'))
        content.addSubview_(del_btn)

        paste_btn = _FMButton.alloc().initWithFrame_(NSMakeRect(cw - 128, 9, 114, 26))
        paste_btn.setTitle_("Paste ↩")
        paste_btn.setBezelStyle_(NSBezelStyleRounded)
        paste_btn.setKeyEquivalent_("\r")
        paste_btn.setFont_(NSFont.systemFontOfSize_(12))
        paste_btn.setTarget_(self._ds)
        paste_btn.setAction_(objc.selector(self._ds.pasteSelected_, signature=b'v@:@'))
        self._paste_btn = paste_btn
        content.addSubview_(paste_btn)

        self._built = True

    def _proxy(self):
        if not hasattr(self, "_proxy_obj"):
            self._proxy_obj = _CtrlProxy.alloc().init()
            self._proxy_obj.ctrl = self
        return self._proxy_obj


# ------------------------------------------------------------------ #
# Proxies
# ------------------------------------------------------------------ #

class _CtrlProxy(NSObject):
    ctrl = None

    def togglePin_(self, sender):
        self.ctrl._toggle_pin()


class _SearchProxy(NSObject):
    controller = None

    def searchChanged_(self, sender):
        self.controller._search_text = sender.stringValue()
        self.controller._apply_filter()


# ------------------------------------------------------------------ #
# Data source + rows
# ------------------------------------------------------------------ #

_THUMB_CACHE = {}   # path → NSImage (โหลดจากดิสก์ครั้งเดียวพอ)


def _thumb_for(path):
    img = _THUMB_CACHE.get(path)
    if img is None:
        img = NSImage.alloc().initWithContentsOfFile_(path)
        if img:
            _THUMB_CACHE[path] = img
            if len(_THUMB_CACHE) > 200:
                _THUMB_CACHE.pop(next(iter(_THUMB_CACHE)))
    return img


def _is_link(text):
    t = text.strip().lower()
    return t.startswith("http://") or t.startswith("https://")


class _DataSource(NSObject):
    controller = None

    def numberOfRowsInTableView_(self, table):
        return len(self.controller._filtered)

    def tableView_heightOfRow_(self, table, row):
        return ROW_H

    def tableViewSelectionDidChange_(self, note):
        self.controller._update_paste_btn()

    def tableView_viewForTableColumn_row_(self, table, col, row):
        items = self.controller._filtered
        if row >= len(items):
            return None
        item = items[row]

        cell = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, WINDOW_W, ROW_H))

        iv = NSImageView.alloc().initWithFrame_(
            NSMakeRect(12, (ROW_H - THUMB) / 2, THUMB, THUMB))
        iv.setImageScaling_(IMG_SCALE)
        iv.setWantsLayer_(True)
        iv.layer().setCornerRadius_(6)
        iv.layer().setMasksToBounds_(True)

        if item["type"] == "image":
            path = item.get("image_path")
            img = _thumb_for(path) if path else None
            if img:
                iv.setImage_(img)
        else:
            text = item.get("text", "")
            sym = _symbol("link" if _is_link(text) else "doc.text")
            if sym:
                iv.setImage_(sym)
                try:
                    iv.setContentTintColor_(NSColor.secondaryLabelColor())
                except Exception:
                    pass
        cell.addSubview_(iv)

        # ชื่อรายการ
        tf = NSTextField.alloc().initWithFrame_(
            NSMakeRect(THUMB + 24, ROW_H - 36, WINDOW_W - THUMB - 40, 18))
        tf.setBezeled_(False); tf.setEditable_(False); tf.setDrawsBackground_(False)
        tf.setFont_(NSFont.systemFontOfSize_weight_(13, NSFontWeightMedium))
        tf.setAlignment_(NSTextAlignmentLeft)
        tf.cell().setLineBreakMode_(NSLineBreakByTruncatingTail)
        if item["type"] == "text":
            tf.setStringValue_(item.get("text", "").replace("\n", " ").strip()[:120])
        else:
            tf.setStringValue_("Image")
        tf.setTextColor_(NSColor.labelColor())
        cell.addSubview_(tf)

        # เวลา
        sub = NSTextField.alloc().initWithFrame_(
            NSMakeRect(THUMB + 24, 8, WINDOW_W - THUMB - 40, 14))
        sub.setBezeled_(False); sub.setEditable_(False); sub.setDrawsBackground_(False)
        sub.setFont_(NSFont.systemFontOfSize_(10.5))
        sub.setTextColor_(NSColor.tertiaryLabelColor())
        sub.setStringValue_(_time_ago(item.get("created_at", "")))
        cell.addSubview_(sub)

        return cell

    # ---- actions ---------------------------------------------------- #

    def _selected_items(self):
        # ห้ามวน firstIndex/indexGreaterThanIndex เทียบกับ NSNotFound เอง —
        # ค่า NSNotFound จริงคือ 2**63-1 ไม่ใช่ 2**64-1 (เคยเทียบผิด → วนไม่จบ 100% CPU)
        table = self.controller._table
        items = self.controller._filtered
        idxs = table.selectedRowIndexes()
        return [items[i] for i in range(len(items)) if idxs.containsIndex_(i)]

    def _do_paste(self, items):
        if not items:
            return
        if self.controller._should_hide_after_paste():
            self.controller.hide()
        self.controller._on_paste_items(items)

    def doubleClick_(self, sender):
        table = self.controller._table
        row = table.clickedRow()
        items = self.controller._filtered
        if 0 <= row < len(items):
            self._do_paste([items[row]])

    def pasteSelected_(self, sender):
        selected = self._selected_items()
        if not selected and self.controller._filtered:
            # ไม่ได้เลือกอะไร → วางรายการล่าสุด (แถวแรก)
            selected = [self.controller._filtered[0]]
        self._do_paste(selected)

    def deleteSelected_(self, sender):
        for item in self._selected_items():
            self.controller._on_delete(item["id"])


def _symbol(name):
    try:
        return NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    except Exception:
        return None
