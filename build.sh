# ============================================================
# Build MiniIDM for Linux — ملف تنفيذي واحد للينكس فيه كل شيء
# شغّل:  bash build.sh   (من نفس المجلد اللي فيه downloader.py)
#
# اللي بيعمله:
#   1) يثبّت PyInstaller والمكتبات
#   2) يلاقي ffmpeg على الجهاز ويحطه جنب البرنامج
#      عشان يتضمّن جوه الملف التنفيذي
#   3) يبني dist/MiniIDM — ملف واحد يشتغل على أي جهاز
#      لينكس من غير Python ولا pip ولا ffmpeg
#
# ملحوظة: بناء نسخة لينكس لازم يتم على لينكس،
# ونسخة ويندوز لازم تتبني على ويندوز (build.bat).
# ============================================================
set -e
cd "$(dirname "$0")"

echo "============================================"
echo " Step 1: Checking Python + tkinter..."
echo "============================================"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python3 is not installed."
  echo "Debian/Ubuntu: sudo apt install python3 python3-pip python3-tk ffmpeg"
  echo "Fedora: sudo dnf install python3 python3-pip python3-tkinter ffmpeg"
  exit 1
fi
python3 --version

if ! python3 -c "import tkinter" 2>/dev/null; then
  echo "tkinter is missing, trying to install it..."
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update && sudo apt-get install -y python3-tk || true
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y python3-tkinter || true
  fi
fi
if ! python3 -c "import tkinter" 2>/dev/null; then
  echo "ERROR: tkinter is still missing."
  echo "Debian/Ubuntu: sudo apt install python3-tk"
  echo "Fedora: sudo dnf install python3-tkinter"
  exit 1
fi

echo ""
echo "============================================"
echo " Step 2: Installing PyInstaller + libraries..."
echo "============================================"
if ! python3 -m pip install --upgrade pyinstaller -r "$(dirname "$0")/requirements.txt"; then
  echo "Retrying with --break-system-packages (Debian/Ubuntu)..."
  python3 -m pip install --upgrade --break-system-packages pyinstaller -r "$(dirname "$0")/requirements.txt"
fi

echo ""
echo "============================================"
echo " Step 3: Finding ffmpeg to bundle inside..."
echo "============================================"
FFMPEG_BIN="$(command -v ffmpeg || true)"
if [ -z "$FFMPEG_BIN" ]; then
  echo "ffmpeg not found, trying to install it..."
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update && sudo apt-get install -y ffmpeg || true
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y ffmpeg || true
  fi
  FFMPEG_BIN="$(command -v ffmpeg || true)"
fi
if [ -n "$FFMPEG_BIN" ]; then
  echo "Found ffmpeg: $FFMPEG_BIN"
  echo "Copying it next to the program so it gets packed INSIDE..."
  cp -L "$FFMPEG_BIN" ./ffmpeg
else
  echo "WARNING: ffmpeg not found on this computer."
  echo "The program will still be built, but YouTube downloads will"
  echo "need ffmpeg installed on the computer that runs it."
  echo "Install it first (Debian/Ubuntu: sudo apt install ffmpeg),"
  echo "then run this script again."
fi

echo ""
echo "============================================"
echo " Step 4: Building MiniIDM (takes a few minutes)..."
echo "============================================"
python3 -m PyInstaller --noconfirm --clean downloader.spec

echo ""
echo "============================================"
echo " Done! Your file is here:"
echo " dist/MiniIDM"
echo ""
echo " Copy it anywhere and run it - no Python,"
echo " no pip, no ffmpeg install needed on that computer."
echo "============================================"
