import json
import os
import uuid
from datetime import datetime, timedelta
from pathlib import Path

STORE_DIR = Path.home() / ".copypath"
IMAGES_DIR = STORE_DIR / "images"
INDEX_FILE = STORE_DIR / "index.json"
SETTINGS_FILE = STORE_DIR / "settings.json"

DEFAULT_SETTINGS = {
    "expiration_days": 30,
    "capture_images": True,
    "icon_position": "menubar",  # menubar | dock
    "setup_done": False,
    "hotkey": "ctrl+shift+v",
    "auto_hide": True,
    "mouse_bridge": True,
}


def ensure_dirs():
    STORE_DIR.mkdir(exist_ok=True)
    IMAGES_DIR.mkdir(exist_ok=True)


def load_settings():
    ensure_dirs()
    if SETTINGS_FILE.exists():
        try:
            with open(SETTINGS_FILE) as f:
                data = json.load(f)
                return {**DEFAULT_SETTINGS, **data}
        except Exception:
            pass
    return dict(DEFAULT_SETTINGS)


def save_settings(settings: dict):
    ensure_dirs()
    with open(SETTINGS_FILE, "w") as f:
        json.dump(settings, f, indent=2)


def load_items():
    ensure_dirs()
    if not INDEX_FILE.exists():
        return []
    try:
        with open(INDEX_FILE) as f:
            return json.load(f)
    except Exception:
        return []


def save_items(items: list):
    ensure_dirs()
    with open(INDEX_FILE, "w") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)


def add_item(items: list, item: dict) -> list:
    # Skip duplicate text at top
    if items and items[0].get("type") == "text" and item.get("type") == "text":
        if items[0].get("text") == item.get("text"):
            return items
    return [item] + items


def delete_item(items: list, item_id: str) -> list:
    for item in items:
        if item.get("id") == item_id and item.get("type") == "image":
            path = item.get("image_path")
            if path and os.path.exists(path):
                os.remove(path)
    return [i for i in items if i.get("id") != item_id]


def purge_expired(items: list, expiration_days: int) -> list:
    cutoff = datetime.now() - timedelta(days=expiration_days)
    cutoff_str = cutoff.isoformat()
    kept = []
    for item in items:
        if item.get("pinned"):
            kept.append(item)
        elif item.get("created_at", "") >= cutoff_str:
            kept.append(item)
        else:
            if item.get("type") == "image":
                path = item.get("image_path")
                if path and os.path.exists(path):
                    os.remove(path)
    return kept


def make_text_item(text: str) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "type": "text",
        "text": text,
        "created_at": datetime.now().isoformat(),
        "pinned": False,
    }


def make_image_item(image_path: str) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "type": "image",
        "image_path": image_path,
        "created_at": datetime.now().isoformat(),
        "pinned": False,
    }


def save_image_to_store(ns_image) -> str | None:
    """Save NSImage to ~/.copypath/images/ and return path."""
    try:
        from AppKit import NSBitmapImageRep, NSPNGFileType
        tiff = ns_image.TIFFRepresentation()
        if not tiff:
            return None
        bitmap = NSBitmapImageRep.imageRepWithData_(tiff)
        png_data = bitmap.representationUsingType_properties_(NSPNGFileType, None)
        if not png_data:
            return None
        filename = str(uuid.uuid4()) + ".png"
        path = str(IMAGES_DIR / filename)
        png_data.writeToFile_atomically_(path, True)
        return path
    except Exception:
        return None
