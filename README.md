<p align="center">
  <img src="assets/icon-preview.png" width="120" alt="CP icon" onerror="this.style.display='none'">
</p>

<h1 align="center">CP — Clipboard for Mac</h1>

<p align="center">
  <b>Win+V style clipboard history for macOS.</b><br>
  Copy many things, paste any of them — text, links, and images.<br>
  Bonus: makes Windows-style mouse Copy/Paste buttons work on your Mac.
</p>

---

## 💙 100% Free — one small ask

CP is completely free. The only thing we ask:
**follow [Bot Please](https://botplease.me) on any one platform** —
we teach Thai SMEs & office workers how to build things like this with AI.

| Platform | Link |
|---|---|
| 🎵 TikTok | [@botplease.me](https://www.tiktok.com/@botplease.me) |
| 📘 Facebook | [Bot Please](https://www.facebook.com/profile.php?id=61576077000830) |
| 📸 Instagram | [@bot.please.me](https://www.instagram.com/bot.please.me/) |
| ▶️ YouTube | [Bot Please](https://www.youtube.com/channel/UCf2rx8YYD3Zx4GDQ-uUe5fw) |
| 💬 LINE | `@botplease` |

---

## ✨ Features

- **⌃⇧V** — clipboard history window pops up at your cursor
  (Spotlight-style frosted glass, doesn't steal focus from the app you're typing in)
- **Double-click an item → it pastes into your document instantly**
- **Multi-select** (⌘-click) → pastes all selected items top-to-bottom
- **🖱️ Mouse bridge** — mice with Windows-style Copy/Paste buttons
  (sending `Ctrl+C` / `Ctrl+V`) just work, in every Mac app
- 📌 Pin the window to keep it open while you work
- 🔍 Search, 🖼️ image capture, ⏳ auto-expiry (7/14/30/90 days)
- Change the shortcut by simply pressing the keys you want
- Menu-bar only — no Dock icon, no clutter

## 📦 Install

1. Download **`CP.app.zip`** from [Releases](../../releases), unzip,
   and drag `CP.app` into **Applications**
2. First launch: **right-click → Open** (the app isn't notarized by Apple —
   it's free software; you only need to do this once)
3. When asked, allow **Accessibility** in
   *System Settings → Privacy & Security → Accessibility*
   — this is what lets CP paste for you and translate mouse buttons.
   CP never reads your screen or keystrokes; the code is right here to check.

That's it. Press **⌃⇧V** and enjoy.

## 🛠 Build from source

```bash
pip3 install -r requirements.txt
bash install.sh        # builds with PyInstaller → installs to /Applications
```

macOS 13+, Python 3.11+. Optional: create a local code-signing certificate
named `CP Dev Signing` so the Accessibility permission survives rebuilds
(see `install.sh`).

## ❓ FAQ

**Why does it need Accessibility permission?**
Two features need to "press keys" on your behalf: auto-paste
(double-click → Cmd+V) and the mouse bridge (Ctrl+C/V → Cmd+C/V).
Without the permission CP still works — you just press Cmd+V yourself.

**My clipboard history — where is it stored?**
Locally only, in `~/.copypath/`. Nothing ever leaves your Mac.

**Ctrl+C in Terminal?**
The mouse bridge automatically steps aside in Terminal, iTerm2, Warp, kitty,
WezTerm, Alacritty and Hyper, so `Ctrl+C` still interrupts processes.

## 🧡 Made with AI

This entire app was built by [Bot Please](https://botplease.me) using
Claude — as a demonstration that non-programmers can ship real Mac apps.
Follow us to learn how.

## License

MIT — see [LICENSE](LICENSE).
