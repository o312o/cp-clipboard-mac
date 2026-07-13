#!/bin/bash
# build อย่างเดียว (ไม่ติดตั้ง) — ใช้ CP.spec เป็นแหล่งความจริงเดียว
# ติดตั้งด้วย: bash install.sh
set -e
cd "$(dirname "$0")"
echo "🔨 Building CP.app จาก CP.spec..."
pyinstaller CP.spec --noconfirm
echo "✅ Done: dist/CP.app  (ติดตั้งด้วย: bash install.sh)"
