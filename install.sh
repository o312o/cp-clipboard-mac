#!/bin/bash
# CP — build + install/update อย่างปลอดภัย
# แก้ปัญหา cp ซ้อน .app และรีสตาร์ทให้อัตโนมัติ
set -e

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"

APP_NAME="CP"
DEST="/Applications/${APP_NAME}.app"
BUILT="$HERE/dist/${APP_NAME}.app"

echo "🔨 [1/4] กำลัง build..."
pyinstaller CP.spec --noconfirm >/tmp/cp_build.log 2>&1 || {
  echo "❌ build ล้มเหลว — ดู log ที่ /tmp/cp_build.log"; exit 1; }

echo "🛑 [2/4] ปิด CP ที่รันอยู่ (ถ้ามี)..."
osascript -e "tell application \"${APP_NAME}\" to quit" 2>/dev/null || true
pkill -f "${DEST}" 2>/dev/null || true
sleep 1

echo "🧹 [3/5] ลบเวอร์ชันเก่าออกหมด (กันไฟล์ซ้อน)..."
rm -rf "$DEST"
# ใช้ ditto — วิธีที่ถูกต้องสำหรับ .app บน macOS (รักษา metadata/signature)
ditto "$BUILT" "$DEST"

echo "✍️  [4/5] sign ด้วย identity ถาวร (สิทธิ์ Accessibility จะไม่หลุดเมื่อ build ใหม่)..."
SIGN_ID="CP Dev Signing"
if security find-identity -v -p codesigning 2>/dev/null | grep -q "$SIGN_ID"; then
  codesign --force --deep --sign "$SIGN_ID" "$DEST" 2>/dev/null || {
    echo "⚠️  sign ไม่สำเร็จ — ใช้ ad-hoc ตามเดิม (สิทธิ์จะหลุดเมื่อ build ใหม่)"; }
  codesign --verify "$DEST" && echo "   ลายเซ็น: $(codesign -dv "$DEST" 2>&1 | grep '^Authority' | head -1)"
else
  echo "⚠️  ไม่พบ identity '$SIGN_ID' — ข้ามการ sign"
fi

echo "✅ [5/5] ติดตั้งแล้วที่ $DEST"
echo ""
echo "เปิดเองด้วย: open \"$DEST\"  (ไม่เปิดอัตโนมัติ กันค้างหน้าจอ)"
# ถ้าต้องการเปิดอัตโนมัติ ใส่ --open
if [ "$1" = "--open" ]; then
  open "$DEST"
  echo "🚀 เปิด CP แล้ว"
fi
