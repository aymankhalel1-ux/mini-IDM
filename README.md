
# Build outputs — do not commit
ffmpeg.exe
ffmpeg
build/
dist/
installer/
__pycache__/
*.pyc

@echo off
REM ============================================================
REM  Build MiniIDM.exe — ملف exe واحد فيه كل شيء (زي IDM)
REM  شغّل الملف ده على جهاز ويندوز، في نفس المجلد اللي فيه
REM  downloader.py و downloader.spec
REM
REM  اللي بيعمله:
REM    1) يثبّت PyInstaller والمكتبات (مرة واحدة)
REM    2) يلاقي ffmpeg على الجهاز ويحطه جنب البرنامج
REM       عشان يتضمّن جوه الـ exe
REM    3) يبني dist\MiniIDM.exe — ملف واحد يشتغل على أي
REM       جهاز ويندوز من غير Python ولا pip ولا ffmpeg
REM
REM  ملحوظة: بناء الـ exe لازم يتم على ويندوز، مينفعش
REM  يتبني من لينكس أو من الموبايل.
REM ============================================================
cd /d %~dp0

echo ============================================
echo  Step 1: Checking Python...
echo ============================================
py --version
if errorlevel 1 (
  echo.
  echo Python is NOT installed, or NOT added to PATH.
  echo Install Python from python.org, tick "Add python.exe to PATH",
  echo then run this file again.
  pause
  exit /b 1
)

echo.
echo ============================================
echo  Step 2: Installing PyInstaller + libraries...
echo ============================================
py -m pip install --upgrade pyinstaller requests yt-dlp pystray pillow
if errorlevel 1 (
  echo.
  echo pip could not install the packages.
  echo Tell Noni and she will send you the installer files.
  pause
  exit /b 1
)

echo.
echo ============================================
echo  Step 3: Finding ffmpeg to bundle inside the exe...
echo ============================================
set "FFMPEG_EXE="
for /f "delims=" %%F in ('where ffmpeg 2^>nul') do set "FFMPEG_EXE=%%F"
if not defined FFMPEG_EXE (
  for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg_*") do (
    for /f "delims=" %%F in ('dir /b /s "%%D\ffmpeg.exe" 2^>nul') do set "FFMPEG_EXE=%%F"
  )
)
if defined FFMPEG_EXE (
  echo Found ffmpeg: %FFMPEG_EXE%
  echo Copying it next to the program so it gets packed INSIDE the exe...
  copy /y "%FFMPEG_EXE%" "%~dp0ffmpeg.exe" >nul
) else (
  echo WARNING: ffmpeg not found on this computer.
  echo The exe will still be built, but YouTube downloads will
  echo need ffmpeg installed on the computer that runs it.
  echo To make it fully standalone, install ffmpeg first with:
  echo   winget install Gyan.FFmpeg
  echo then run this file again.
  echo.
  pause
)

echo.
echo ============================================
echo  Step 4: Building MiniIDM.exe (takes a few minutes)...
echo ============================================
py -m PyInstaller --noconfirm --clean downloader.spec
if errorlevel 1 (
  echo.
  echo Build failed - copy the last error lines and send them to Noni.
  pause
  exit /b 1
)

echo.
echo ============================================
echo  Done! Your file is here:
echo  dist\MiniIDM.exe
echo.
echo  Copy it anywhere and double-click it - no Python,
echo  no pip, no ffmpeg install needed on that computer.
echo  If Windows warns about an unknown publisher, click
echo  "More info" then "Run anyway" - normal for a homemade exe.
echo.
echo  To make a real installer (Setup.exe like IDM):
echo  install Inno Setup (free), open installer.iss and
echo  press Compile - the installer appears in "installer".
echo ============================================
pause

#!/usr/bin/env bash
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
if ! python3 -m pip install --upgrade pyinstaller requests yt-dlp; then
  echo "Retrying with --break-system-packages (Debian/Ubuntu)..."
  python3 -m pip install --upgrade --break-system-packages pyinstaller requests yt-dlp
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

import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.parse
from tkinter import ttk, filedialog, messagebox
from concurrent.futures import ThreadPoolExecutor
import requests
import yt_dlp

# أيقونة جنب الساعة (System Tray) — اختيارية: لو المكتبة مش موجودة
# البرنامج بيشتغل عادي بس قفل النافذة بيقفل البرنامج خالص
try:
    import pystray
    from PIL import Image, ImageDraw
    _TRAY_AVAILABLE = True
except Exception:
    pystray = None
    Image = None
    ImageDraw = None
    _TRAY_AVAILABLE = False


def _find_ffmpeg():
    """يلاقي ffmpeg: من النظام أولاً، ولو مش موجود يدور جنب البرنامج/الـ exe
    أو جوه مجلد PyInstaller (عشان النسخة المحزومة exe تشتغل من غير تثبيت)."""
    p = shutil.which("ffmpeg")
    if p:
        return p
    exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    # جنب الملف التنفيذي / السكربت
    base = os.path.dirname(sys.executable if getattr(sys, "frozen", False)
                           else os.path.abspath(__file__))
    cand = os.path.join(base, exe_name)
    if os.path.isfile(cand):
        return cand
    # جوه حزمة PyInstaller
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = os.path.join(meipass, exe_name)
        if os.path.isfile(cand):
            return cand
    return None


class _Paused(Exception):
    """يتقال لما المستخدم يوقف التحميل مؤقتاً — مش خطأ، والملفات الجزئية بتفضل
    عشان الاستئناف يكمّل من مكان ما وقف."""


class _TokenBucket:
    """حد سرعة إجمالي آمن خيطياً: كل خيوط التحميل المباشر بتسحب من نفس
    الدلو، فالمجموع ما يعدّيش الحد اللي اختاره المستخدم."""

    def __init__(self):
        self._lock = threading.Lock()
        self._rate = 0          # بايت/ثانية — صفر يعني بدون حد
        self._tokens = 0.0
        self._updated = time.monotonic()

    def set_rate(self, bytes_per_sec):
        with self._lock:
            self._rate = max(0, int(bytes_per_sec or 0))
            self._tokens = 0.0
            self._updated = time.monotonic()

    def acquire(self, count, pause_event=None):
        """يستنى لحد ما يبقى مسموح بكتابة count بايت. لو المستخدم وقّف
        التحميل أثناء الانتظار بيرمي _Paused على طول."""
        while True:
            if pause_event is not None and pause_event.is_set():
                raise _Paused()
            with self._lock:
                if self._rate <= 0:
                    return
                now = time.monotonic()
                # الدلو بيتملى بمعدل الحد، وبسعة ثانية واحدة بالكتير
                # عشان ما يحصلش دفعة كبيرة بعد فترة سكون
                self._tokens = min(float(self._rate),
                                   self._tokens + (now - self._updated) * self._rate)
                self._updated = now
                if self._tokens >= count:
                    self._tokens -= count
                    return
                wait = (count - self._tokens) / self._rate
            time.sleep(min(max(wait, 0.01), 0.25))


def _sanitize_filename(name):
    """ينضّف اسم ملف جاي من السيرفر أو الرابط: يفك ترميز URL، يشيل أي
    مسارات أو رموز خطرة على ويندوز، ويمنع الأسماء الفاضية أو النقط."""
    name = urllib.parse.unquote(name or "")
    name = name.replace("\\", "/").split("/")[-1].strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = name.strip(" .")
    if not name or name in (".", ".."):
        return "downloaded_file"
    # أسماء محجوزة في ويندوز (CON, PRN, AUX, NUL, COM1...) ما تنفعش اسم ملف
    stem = name.split(".")[0].upper()
    if stem in ("CON", "PRN", "AUX", "NUL") or re.fullmatch(r"(COM|LPT)[1-9]", stem):
        name = "_" + name
    return name


def _filename_from_disposition(header):
    """يطلع اسم الملف من Content-Disposition (بيدعم filename*=UTF-8''...)."""
    if not header:
        return None
    m = re.search(r"filename\*\s*=\s*([^;]+)", header, re.IGNORECASE)
    if m:
        value = m.group(1).strip().strip('"')
        # الشكل: UTF-8''اسم%20الملف
        parts = value.split("''", 1)
        if len(parts) == 2:
            value = parts[1]
        return _sanitize_filename(value)
    m = re.search(r'filename\s*=\s*("[^"]*"|[^;]+)', header, re.IGNORECASE)
    if m:
        return _sanitize_filename(m.group(1).strip().strip('"'))
    return None


class DownloadManagerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("مدير التحميلات - Mini IDM")
        self.root.geometry("700x620")
        self.root.resizable(True, True)

        self.save_path = os.path.join(os.path.expanduser("~"), "Downloads")
        self.available_qualities = {}
        # الرابط اللي الجودات المعروضة في القايمة تخصه — عشان ما نطبقش جودة
        # فيديو قديم على رابط جديد بالغلط
        self._qualities_url = None
        # نافذة اختيار الجودة مفتوحة دلوقتي؟ (عشان ما تتفتحش مرتين من الإضافة)
        self._quality_dialog_open = False
        # تتبّع مرحلة الدمج عشان نوري الوقت اللي مرّ فيها
        self._merging = False
        self._merge_start = 0
        # عدد أجزاء التحميل المتوازي (المستخدم يختاره من القائمة، وبيتحفظ)
        self._parts_value = 8
        # كام تحميل يشتغل في نفس الوقت (1/2/3 — الافتراضي 1 زي قبل كده)
        self._concurrent_value = 1
        # حد السرعة بالميجا/ثانية (صفر = بدون حد)
        self._speed_limit_mbps = 0.0
        self._rate_limiter = _TokenBucket()
        # تصنيف تلقائي في مجلدات تحت مسار الحفظ (مضغوط/برامج/فيديو...)
        self._categorize = True

        # طابور التحميلات: قائمة مهام + موزّع خلفي بيشغّل لحد العدد المختار بالتوازي
        self.jobs = []
        self._job_counter = 0
        self._active_jobs = set()
        self._queue_lock = threading.Lock()
        self._ui_refresh_pending = False
        threading.Thread(target=self._queue_worker, daemon=True).start()

        # مستمع محلي لإضافة المتصفح: بيستقبل روابط من الإضافة على نفس الجهاز بس
        self._extension_listener_on = False
        threading.Thread(target=self._start_extension_listener, daemon=True).start()

        self._build_ui()
        # استرجاع حالة النافذة والقايمة من آخر مرة (الحجم، التكبير، إخفاء القايمة)
        self._apply_saved_state()
        # أيقونة جنب الساعة: قفل النافذة بيستخبى البرنامج في الخلفية
        # والاعتراض يفضل شغال (زي IDM)، والإغلاق الحقيقي من قايمة الأيقونة
        self._tray_icon = None
        self._start_tray()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if "--tray" in sys.argv and self._tray_icon is not None:
            # التشغيل مع ويندوز: يبدأ مستخبي جنب الساعة
            self.root.withdraw()

    @property
    def _active_job(self):
        """أول مهمة شغالة دلوقتي (للأزرار من غير تحديد صف) أو None."""
        with self._queue_lock:
            for job in self.jobs:
                if job["id"] in self._active_jobs and not job["removed"]:
                    return job
        return None

    @_active_job.setter
    def _active_job(self, job):
        with self._queue_lock:
            if job is None:
                self._active_jobs.clear()
            else:
                self._active_jobs.add(job["id"])

    def _build_file_menu(self):
        """قائمة "الملف" في أعلى النافذة:
        تصغير (يفضل شغال في الخلفية) / حد السرعة / خروج نهائي.
        حد السرعة من القائمة هو نفسه اختيار صف الإعدادات وبيتزامن معاه."""
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(
            label="تصغير (يفضل شغال في الخلفية)",
            command=self._minimize_to_background)
        speed_menu = tk.Menu(file_menu, tearoff=0)
        self._speed_menu_var = tk.DoubleVar(value=self._speed_limit_mbps)
        for label, value in (("بلا حد", 0.0), ("1 ميجا/ث", 1.0),
                             ("2 ميجا/ث", 2.0), ("5 ميجا/ث", 5.0),
                             ("10 ميجا/ث", 10.0)):
            speed_menu.add_radiobutton(
                label=label, value=value, variable=self._speed_menu_var,
                command=lambda v=value: self._set_speed_limit(v))
        file_menu.add_cascade(label="حد السرعة", menu=speed_menu)
        file_menu.add_separator()
        file_menu.add_command(label="خروج نهائي", command=self._exit_app)
        menubar.add_cascade(label="الملف", menu=file_menu)
        self.root.config(menu=menubar)
        self._file_menu = file_menu
        self._speed_menu = speed_menu

    def _minimize_to_background(self):
        """تصغير النافذة والبرنامج يفضل شغال في الخلفية جنب الساعة —
        الاعتراض من المتصفح والتحميلات الشغالة ما يقفوش."""
        self._save_window_state()
        if getattr(self, "_tray_icon", None) is not None:
            self.root.withdraw()
            self.update_status("البرنامج شغال في الخلفية جنب الساعة — "
                               "دوس على الأيقونة عشان تفتحه")
        else:
            # مفيش أيقونة ساعة — تصغير عادي لشريط المهام والبرنامج شغال
            self.root.iconify()

    def _build_ui(self):
        # قائمة "الملف" فوق النافذة — تصغير في الخلفية، حد السرعة، خروج نهائي
        self._build_file_menu()
        # إطار الرابط
        url_frame = ttk.LabelFrame(self.root, text="رابط التحميل (فيديو أو ملف مباشر)", padding=10)
        url_frame.pack(fill="x", padx=15, pady=10)

        self.url_entry = ttk.Entry(url_frame, width=55)
        self.url_entry.pack(side="left", padx=(0, 10), expand=True, fill="x")
        # Ctrl+V ممكن ما يشتغلش لما الكيبورد يكون عربي، فبنربطه يدوياً
        self.url_entry.bind("<Control-v>", self._on_paste_key)
        self.url_entry.bind("<Control-V>", self._on_paste_key)

        self.fetch_btn = ttk.Button(url_frame, text="جلب الجودات", command=self.start_fetch_qualities)
        self.fetch_btn.pack(side="right")

        # زر لصق: بديل مضمون لـ Ctrl+V في أي لغة كيبورد
        self.paste_btn = ttk.Button(url_frame, text="📋 لصق", command=self.paste_url)
        self.paste_btn.pack(side="right", padx=(0, 5))

        # إطار اختيار الجودة (لليوتيوب)
        quality_frame = ttk.Frame(self.root, padding=(15, 5))
        quality_frame.pack(fill="x")

        ttk.Label(quality_frame, text="الجودة (للفيديو):").pack(side="left", padx=(0, 10))
        self.quality_combo = ttk.Combobox(quality_frame, state="readonly", width=35)
        self.quality_combo.set("اختر الجودة بعد جلبها (أو اتركه للروابط المباشرة)")
        self.quality_combo.pack(side="left", fill="x", expand=True)

        # عدد أجزاء التحميل المتوازي — أكثر = أسرع مع سيرفرات بتحدد سرعة الاتصال
        ttk.Label(quality_frame, text="عدد الأجزاء:").pack(side="left", padx=(15, 5))
        self.parts_combo = ttk.Combobox(quality_frame, state="readonly", width=5,
                                        values=("4", "8", "16", "32"))
        self.parts_combo.set("8")
        self.parts_combo.pack(side="left")
        self.parts_combo.bind("<<ComboboxSelected>>", self._on_parts_changed)

        # إعدادات إضافية: تحميلات متزامنة + حد سرعة + تصنيف تلقائي
        settings_frame = ttk.Frame(self.root, padding=(15, 0))
        settings_frame.pack(fill="x")

        ttk.Label(settings_frame, text="تحميلات في نفس الوقت:").pack(side="left", padx=(0, 5))
        self.concurrent_combo = ttk.Combobox(settings_frame, state="readonly", width=4,
                                             values=("1", "2", "3"))
        self.concurrent_combo.set("1")
        self.concurrent_combo.pack(side="left", padx=(0, 15))
        self.concurrent_combo.bind("<<ComboboxSelected>>", self._on_concurrent_changed)

        ttk.Label(settings_frame, text="حد السرعة (ميجا/ث):").pack(side="left", padx=(0, 5))
        self.speed_combo = ttk.Combobox(
            settings_frame, state="readonly", width=9,
            values=("بدون حد", "0.5", "1", "2", "5", "10"))
        self.speed_combo.set("بدون حد")
        self.speed_combo.pack(side="left", padx=(0, 15))
        self.speed_combo.bind("<<ComboboxSelected>>", self._on_speed_changed)

        self.categorize_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(settings_frame, text="تصنيف تلقائي في مجلدات",
                        variable=self.categorize_var,
                        command=self._on_categorize_changed).pack(side="left")

        # إطار مسار الحفظ
        path_frame = ttk.Frame(self.root, padding=(15, 10))
        path_frame.pack(fill="x")

        ttk.Label(path_frame, text="مسار الحفظ:").pack(side="left", padx=(0, 10))
        self.path_label = ttk.Label(path_frame, text=self.save_path, relief="sunken", width=42)
        self.path_label.pack(side="left", padx=(0, 10), fill="x", expand=True)

        ttk.Button(path_frame, text="تغيير المسار", command=self.choose_directory).pack(side="right")
        ttk.Button(path_frame, text="📂 فتح المجلد", command=self.open_save_folder).pack(side="right", padx=(0, 5))

        # شريط التقدم والحالة
        progress_frame = ttk.LabelFrame(self.root, text="حالة التحميل", padding=10)
        progress_frame.pack(fill="x", padx=15, pady=10)

        self.progress_bar = ttk.Progressbar(progress_frame, orient="horizontal", length=540, mode="determinate")
        self.progress_bar.pack(pady=5)

        self.status_label = ttk.Label(progress_frame, text="جاهز للتحميل")
        self.status_label.pack()

        # أزرار الطابور
        queue_btn_frame = ttk.Frame(self.root, padding=(15, 5))
        queue_btn_frame.pack(fill="x")

        self.download_btn = ttk.Button(queue_btn_frame, text="⬇ بدء التحميل",
                                       command=self.start_download)
        self.download_btn.pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text="⏸ إيقاف مؤقت",
                   command=self.pause_selected).pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text="▶ متابعة",
                   command=self.resume_selected).pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text="🔄 إعادة المحاولة",
                   command=self.retry_selected).pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text="🗑 حذف",
                   command=self.delete_selected).pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text="🧹 مسح المكتمل",
                   command=self.clear_finished).pack(side="left")

        # قائمة التحميلات
        queue_frame = ttk.LabelFrame(self.root, text="قائمة التحميلات", padding=5)
        queue_frame.pack(fill="both", expand=True, padx=15, pady=5)

        # زر تصغير/تكبير القائمة
        self.queue_visible = True
        self.queue_toggle_btn = ttk.Button(queue_frame, text="🔽 تصغير القائمة",
                                           command=self.toggle_queue)
        self.queue_toggle_btn.pack(anchor="w")

        self.queue_tree = ttk.Treeview(queue_frame, columns=("status", "progress"),
                                       show="tree headings", height=8)
        self.queue_tree.heading("#0", text="الرابط / الاسم")
        self.queue_tree.heading("status", text="الحالة")
        self.queue_tree.heading("progress", text="النسبة")
        self.queue_tree.column("#0", width=380)
        self.queue_tree.column("status", width=130)
        self.queue_tree.column("progress", width=70)
        self.queue_tree.pack(fill="both", expand=True)

        # التشغيل التلقائي مع ويندوز (مستخبي جنب الساعة) — ويندوز بس
        if sys.platform == "win32":
            self.autostart_var = tk.BooleanVar(value=self._autostart_enabled())
            ttk.Checkbutton(
                self.root,
                text="🚀 تشغيل مع ويندوز (مستخبي جنب الساعة)",
                variable=self.autostart_var,
                command=self._toggle_autostart,
            ).pack(pady=(0, 2))

        # زر "عن البرنامج" + سطر المطوّر — زي بطاقة About في تطبيق العربية
        ttk.Button(self.root, text="ℹ️ عن البرنامج", command=self.show_about).pack(pady=(0, 2))
        ttk.Label(self.root, text="المطوّر: أيمن خليل — aymankhalel@hotmail.com").pack(pady=(0, 10))

    def show_about(self):
        """نافذة تعريف بالبرنامج والمطوّر."""
        if self._extension_listener_on:
            ext = "إضافة المتصفح: شغالة ✅ (افتح أي فيديو ودوس زرار التحميل)"
        else:
            ext = "إضافة المتصفح: مش شغالة (المنفذ مشغول)"
        if self._tray_icon is not None:
            tray = ("\n\nقفل النافذة بيستخبى البرنامج جنب الساعة ويكمّل شغل "
                    "في الخلفية.\nالإغلاق الحقيقي: كليك يمين على الأيقونة "
                    "← إغلاق البرنامج.")
        else:
            tray = ""
        messagebox.showinfo(
            "عن البرنامج",
            "Mini IDM — مدير التحميلات\n"
            "الإصدار 1.0\n\n"
            "المطوّر: أيمن خليل\n"
            "البريد الإلكتروني:\n"
            "aymankhalel@hotmail.com\n"
            "aymankhalel1@gmail.com\n\n"
            + ext + tray,
        )

    def choose_directory(self):
        folder = filedialog.askdirectory(initialdir=self.save_path)
        if folder:
            self.save_path = folder
            self.path_label.config(text=self.save_path)

    def paste_url(self):
        """يلصق الرابط المنسوخ في خانة الرابط.
        بديل مضمون لـ Ctrl+V اللي ممكن ما يشتغلش لما الكيبورد يكون عربي."""
        try:
            text = self.root.clipboard_get()
        except Exception:
            text = ""
        text = (text or "").strip()
        if not text:
            messagebox.showwarning("تنبيه", "الحافظة فاضية أو مفيش نص منسوخ.")
            return
        self.url_entry.delete(0, tk.END)
        self.url_entry.insert(0, text)

    def _on_paste_key(self, event):
        self.paste_url()
        return "break"

    def open_save_folder(self):
        """يفتح مجلد التحميل في مستكشف الملفات — زي IDM.
        لو فيه تحميل محدد أو آخر تحميل معروف مكانه، يفتح مجلده هو
        (مجلد التصنيف مثلاً) بدل مسار الحفظ العام."""
        folder = self.save_path
        job = self._selected_job()
        if job is None:
            with self._queue_lock:
                for candidate in reversed(self.jobs):
                    if candidate.get("filepath"):
                        job = candidate
                        break
        if job is not None and job.get("filepath"):
            job_folder = os.path.dirname(job["filepath"])
            if os.path.isdir(job_folder):
                folder = job_folder
        if not os.path.isdir(folder):
            messagebox.showwarning("تنبيه", f"المجلد غير موجود:\n{folder}")
            return
        try:
            if os.name == "nt":
                os.startfile(folder)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as e:
            messagebox.showerror("خطأ", f"تعذر فتح المجلد:\n{e}")

    def is_youtube_url(self, url):
        return "youtube.com" in url or "youtu.be" in url

    # امتدادات الملفات المباشرة — الروابط دي تنزل بالتحميل المتعدد مش بأداة الفيديو
    DIRECT_EXTS = (".mp4", ".mp3", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".wmv",
                   ".flv", ".ts", ".mts", ".zip", ".rar", ".7z", ".tar", ".gz", ".tgz",
                   ".bz2", ".xz", ".zst", ".exe", ".msi", ".cab", ".appx", ".appxbundle",
                   ".msix", ".msixbundle", ".dmg", ".pkg", ".deb", ".rpm", ".apk",
                   ".crx", ".xpi", ".bin", ".img", ".iso", ".pdf", ".doc", ".docx",
                   ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".rtf",
                   ".csv", ".epub", ".mobi", ".jpg", ".jpeg", ".png", ".gif", ".webp",
                   ".flac", ".wav", ".ogg", ".m4a", ".aac", ".wma", ".torrent")

    # مجلدات التصنيف التلقائي حسب الامتداد — زي تصنيفات IDM
    CATEGORY_EXTS = {
        "مضغوط": (".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst"),
        "برامج": (".exe", ".msi", ".cab", ".appx", ".appxbundle", ".msix",
                  ".msixbundle", ".dmg", ".pkg", ".deb", ".rpm", ".apk", ".crx",
                  ".xpi", ".bin", ".img", ".iso", ".torrent"),
        "فيديو": (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".wmv",
                  ".flv", ".ts", ".mts"),
        "صوت": (".mp3", ".flac", ".wav", ".ogg", ".m4a", ".aac", ".wma"),
        "مستندات": (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
                    ".odt", ".ods", ".odp", ".rtf", ".csv", ".epub", ".mobi"),
        "صور": (".jpg", ".jpeg", ".png", ".gif", ".webp"),
    }

    # أنواع محتوى من السيرفر معناها "ده ملف" مش صفحة ويب
    _DIRECT_CONTENT_TYPES = (
        "application/octet-stream", "application/zip", "application/x-rar-compressed",
        "application/vnd.rar", "application/x-7z-compressed", "application/gzip",
        "application/x-gzip", "application/x-tar", "application/x-bzip2",
        "application/x-xz", "application/zstd", "application/pdf",
        "application/msword", "application/vnd.ms-excel",
        "application/vnd.ms-powerpoint", "application/vnd.openxmlformats-officedocument",
        "application/vnd.oasis.opendocument", "application/epub+zip",
        "application/x-mobipocket-ebook", "application/x-msdownload",
        "application/x-msi", "application/vnd.microsoft.portable-executable",
        "application/vnd.ms-appx", "application/vnd.ms-appx.bundle",
        "application/appx", "application/appxbundle", "application/msix",
        "application/msixbundle", "application/vnd.android.package-archive",
        "application/x-apple-diskimage", "application/x-debian-package",
        "application/x-rpm", "application/x-iso9660-image",
        "application/x-bittorrent", "application/x-chrome-extension",
    )
    # امتداد يتلزق في اسم الملف لو السيرفر بعت نوع معروف والاسم من غير امتداد
    _CONTENT_TYPE_EXT = {
        "application/zip": ".zip", "application/x-rar-compressed": ".rar",
        "application/vnd.rar": ".rar", "application/x-7z-compressed": ".7z",
        "application/gzip": ".gz", "application/x-tar": ".tar",
        "application/pdf": ".pdf", "application/epub+zip": ".epub",
        "application/vnd.android.package-archive": ".apk",
        "application/x-iso9660-image": ".iso", "video/mp4": ".mp4",
        "audio/mpeg": ".mp3",
    }

    def _looks_like_direct_file(self, url):
        path = url.split("?")[0].split("#")[0].lower()
        return path.endswith(self.DIRECT_EXTS)

    def _category_for(self, filename="", content_type=""):
        """اسم مجلد التصنيف لملف: بالامتداد الأول، ولو مش معروف بنوع المحتوى."""
        lower = (filename or "").lower()
        for category, exts in self.CATEGORY_EXTS.items():
            if lower.endswith(exts):
                return category
        ctype = (content_type or "").split(";")[0].strip().lower()
        if ctype.startswith("video/"):
            return "فيديو"
        if ctype.startswith("audio/"):
            return "صوت"
        if ctype.startswith("image/"):
            return "صور"
        if ctype in ("application/zip", "application/x-rar-compressed",
                     "application/vnd.rar", "application/x-7z-compressed",
                     "application/gzip", "application/x-gzip", "application/x-tar",
                     "application/x-bzip2", "application/x-xz", "application/zstd"):
            return "مضغوط"
        if ctype in ("application/pdf", "application/msword",
                     "application/epub+zip") or "officedocument" in ctype \
                or "opendocument" in ctype:
            return "مستندات"
        if ctype.startswith("application/") and ctype != "application/octet-stream":
            return "برامج"
        return "أخرى"

    def _target_dir(self, filename="", content_type="", media_kind=None):
        """المجلد اللي الملف هينزل فيه: مسار الحفظ نفسه لو التصنيف مقفول،
        أو مجلد التصنيف تحته (بيتنشئ وقت الحاجة بس) لو شغال."""
        if not self._categorize:
            return self.save_path
        category = media_kind or self._category_for(filename, content_type)
        folder = os.path.join(self.save_path, category)
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:
            return self.save_path
        return folder

    def _head_info(self, url):
        """يجيب معلومات الملف من السيرفر من غير ما ينزّله: HEAD الأول، ولو
        السيرفر رفضه أو فشل نجرب GET بطلب بايت واحد ونقفل على طول.
        يرجع قاموس أو None لو معرفناش نوصل."""
        response = None
        try:
            response = requests.head(url, allow_redirects=True, timeout=6)
            if response.status_code >= 400:
                response.close()
                response = None
        except Exception:
            response = None
        if response is None:
            try:
                response = requests.get(url, headers={"Range": "bytes=0-0"},
                                        stream=True, timeout=6)
                if response.status_code >= 400:
                    response.close()
                    return None
            except Exception:
                return None
        try:
            headers = response.headers
            total = 0
            content_range = headers.get("content-range", "")
            m = re.search(r"/(\d+)\s*$", content_range or "")
            if m:
                total = int(m.group(1))
            elif response.request.method == "HEAD" or response.status_code == 200:
                total = int(headers.get("content-length", 0) or 0)
            info = {
                "final_url": response.url or url,
                "filename": _filename_from_disposition(
                    headers.get("content-disposition", "")),
                "disposition": (headers.get("content-disposition", "") or "").lower(),
                "content_type": (headers.get("content-type", "") or "")
                                .split(";")[0].strip().lower(),
                "total_size": total,
                "accept_ranges": (headers.get("accept-ranges", "") or "").lower() == "bytes"
                                 or response.status_code == 206,
            }
            # سيرفرات بتدعم Range بس ما بتعلنش في HEAD — نتأكد بطلب بايت
            # واحد عشان التقسيم الديناميكي يشتغل عليها برضه
            looks_file = (self._looks_like_direct_file(info["final_url"])
                          or (info["filename"] or "").lower().endswith(self.DIRECT_EXTS)
                          or info["content_type"] in self._DIRECT_CONTENT_TYPES
                          or info["content_type"].startswith(("video/", "audio/")))
            if not info["accept_ranges"] and looks_file \
                    and response.request.method == "HEAD":
                try:
                    probe = requests.get(url, headers={"Range": "bytes=0-0"},
                                         stream=True, timeout=6)
                    try:
                        if probe.status_code == 206:
                            info["accept_ranges"] = True
                            m2 = re.search(r"/(\d+)\s*$",
                                           probe.headers.get("content-range", "") or "")
                            if m2 and not info["total_size"]:
                                info["total_size"] = int(m2.group(1))
                    finally:
                        probe.close()
                except Exception:
                    pass
            return info
        except Exception:
            return None
        finally:
            try:
                response.close()
            except Exception:
                pass

    def _probe_direct_file(self, url):
        """لرابط من غير امتداد معروف: يسأل السيرفر ده ملف ولا صفحة؟
        يرجع معلومات الملف لو ملف مباشر (زي ZIP من GitHub أو msix برابط
        من غير امتداد)، وNone لو صفحة (text/html) أو معرفناش — وساعتها
        السلوك الحالي بيكمّل زي ما هو."""
        info = self._head_info(url)
        if not info:
            return None
        filename = info["filename"] or ""
        if filename and filename.lower().endswith(self.DIRECT_EXTS):
            return info
        if self._looks_like_direct_file(info["final_url"]):
            return info
        ctype = info["content_type"]
        if ctype in ("text/html", "application/xhtml+xml", "application/json",
                     "text/plain", "text/javascript", "application/javascript"):
            return None
        if "attachment" in info["disposition"]:
            return info
        if ctype.startswith(("video/", "audio/", "image/")):
            return info
        if ctype in self._DIRECT_CONTENT_TYPES:
            return info
        return None

    def _probe_media(self, url):
        """يفحص الرابط بأداة الفيديو: يرجع معلومات الفيديو لو الموقع مدعوم، وإلا None."""
        try:
            ydl_opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
                        "socket_timeout": 20}
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
            if info and info.get("formats"):
                return info
        except Exception:
            pass
        return None

    def _download_auto(self, job):
        """يختار طريقة التحميل لوحده: فيديو (أي موقع مدعوم) أو ملف مباشر.
        الرابط اللي من غير امتداد بنسأل السيرفر عنه الأول (ملف ولا صفحة؟)
        قبل فحص أداة الفيديو — صفحات الفيديو text/html بتفضل تروح للميديا."""
        url = job["url"]
        job.pop("_probe", None)
        if self._looks_like_direct_file(url):
            self._download_direct_file(job)
        elif self.is_youtube_url(url):
            self._download_media(job)
        else:
            probe = self._probe_direct_file(url)
            if probe:
                job["_probe"] = probe
                self._download_direct_file(job)
            elif self._probe_media(url):
                self._download_media(job)
            else:
                self._download_direct_file(job)

    # ================= إضافة المتصفح =================
    EXTENSION_PORT = 8765   # منفذ محلي بس (127.0.0.1) — الإضافة بتكلم البرنامج منه

    def _start_extension_listener(self):
        """سيرفر محلي صغير: الإضافة بتبعت رابط فيديو/ملف فيتضاف للطابور.
        مربوط على 127.0.0.1 بس، فمحدش من برّه الجهاز يقدر يوصله.
        لو المنفذ مشغول (مثلاً نسخة تانية من البرنامج) بيتخطى بهدوء."""
        app = self

        class _ExtensionHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send_json(self, data, code=200):
                body = json.dumps(data, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # الإضافة قفلت الاتصال قبل ما تقرأ الرد — مش مشكلة

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/ping":
                    self._send_json({"ok": True, "app": "Mini IDM"})
                    return
                if parsed.path == "/add":
                    q = urllib.parse.parse_qs(parsed.query)
                    url = (q.get("url") or [""])[0].strip()
                    ok, msg = app._extension_add_url(url)
                    self._send_json({"ok": ok, "message": msg})
                    return
                if parsed.path == "/open":
                    # زرار الفيديو في المتصفح: الرابط بس يروح للبرنامج،
                    # ونافذته تتجاب لقدام عشان المستخدم يختار الجودة ويدوس بدء التحميل
                    q = urllib.parse.parse_qs(parsed.query)
                    url = (q.get("url") or [""])[0].strip()
                    ok, msg = app._extension_open_url(url)
                    self._send_json({"ok": ok, "message": msg})
                    return
                if parsed.path == "/show":
                    # نسخة تانية اتفتحت والبرنامج شغال في الخلفية:
                    # نظهر النافذة بدل ما نفتح نسخة جديدة
                    app.root.after(0, app._bring_to_front)
                    self._send_json({"ok": True, "message": "تم إظهار البرنامج"})
                    return
                self._send_json({"ok": False, "message": "مسار غير معروف"}, 404)

        try:
            server = http.server.ThreadingHTTPServer(
                ("127.0.0.1", self.EXTENSION_PORT), _ExtensionHandler)
        except OSError:
            return
        self._extension_listener_on = True
        try:
            server.serve_forever()
        except Exception:
            pass
        finally:
            self._extension_listener_on = False

    def _extension_add_url(self, url):
        """يضيف رابط جاي من إضافة المتصفح — مع رفض الروابط الغلط والمكررة.
        الملف المباشر بيتضاف للطابور على طول، أما الفيديو فالرابط بس يروح
        للبرنامج ونافذته تتجاب لقدام عشان المستخدم يختار الجودة ويدوس
        بدء التحميل — من غير تحميل أوتوماتيك."""
        if not url or not (url.startswith("http://") or url.startswith("https://")):
            return False, "رابط غير صالح"
        with self._queue_lock:
            for job in self.jobs:
                if (not job["removed"] and job["url"] == url
                        and job["status"] in ("waiting", "downloading", "paused", "retrying")):
                    return False, "الرابط موجود في الطابور بالفعل"
        if self._looks_like_direct_file(url):
            self._new_job(url)
            self.update_status("وصل رابط من المتصفح 🌐")
            return True, "تمت الإضافة إلى الطابور ✅"
        # فيديو: الرابط بس يروح للبرنامج، ونافذته تتجاب لقدام
        return self._extension_open_url(url)

    def _extension_open_url(self, url):
        """رابط فيديو جاي من الإضافة: يتحط في خانة الرابط بس (من غير تحميل)،
        ونافذة البرنامج تتجاب لقدام عشان المستخدم يختار الجودة ويدوس بدء التحميل.
        لو الرابط موجود في الطابور أصلاً بيرفضه عشان ما يتضافش مرتين."""
        if not url or not (url.startswith("http://") or url.startswith("https://")):
            return False, "رابط غير صالح"
        with self._queue_lock:
            for job in self.jobs:
                if (not job["removed"] and job["url"] == url
                        and job["status"] in ("waiting", "downloading", "paused", "retrying")):
                    return False, "الرابط موجود في الطابور بالفعل"
        self.root.after(0, lambda: self._open_url_in_app(url))
        return True, "تم إرسال الرابط إلى البرنامج — اختر الجودة ودوس بدء التحميل"

    def _open_url_in_app(self, url):
        """(في خيط الواجهة) يحط الرابط في الخانة، يجيب النافذة لقدام،
        ويجلب الجودات أوتوماتيك لو الرابط فيديو (الملف المباشر ملهوش جودة)."""
        self.url_entry.delete(0, tk.END)
        self.url_entry.insert(0, url)
        # رابط جديد: جودات الفيديو اللي قبله ما تنفعش معاه — نمسحها فوراً
        # عشان ما تفضلش جودة قديمة معروضة جنب رابط جديد
        self.available_qualities.clear()
        self._qualities_url = None
        self.quality_combo["values"] = []
        self.quality_combo.set("")
        self._pending_fetch_url = url
        self._bring_to_front()
        if self._looks_like_direct_file(url):
            self.update_status("وصل رابط من المتصفح — دوس بدء التحميل", 0)
            return
        self.update_status("جاري جلب الجودات المتاحة...", 0)
        self.fetch_btn.config(state="disabled")
        # جلب أوتوماتيك: لو فشل (رابط ملف من غير امتداد، أو موقع مش مدعوم)
        # مفيش نافذة خطأ — الرابط جاهز والتحميل نفسه هيشتغل
        threading.Thread(target=self._fetch_media_qualities, args=(url, False),
                         daemon=True).start()

    def _bring_to_front(self):
        """يجيب نافذة البرنامج لقدام فوق كل النوافذ (حتى لو متصغّرة في شريط المهام)."""
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(500, lambda: self.root.attributes("-topmost", False))
            self.root.focus_force()
        except Exception:
            pass

    def update_status(self, text, progress=None):
        self.root.after(0, lambda: self.status_label.config(text=text))
        if progress is not None:
            self.root.after(0, lambda: self.progress_bar.config(value=progress))

    # ================= طابور التحميلات =================
    MAX_ATTEMPTS = 3   # عدد المحاولات التلقائية قبل ما المهمة تفشل نهائياً
    RETRY_DELAY = 5    # ثواني بين المحاولة والتانية

    def _new_job(self, url, quality_label=None, format_code=None):
        """يضيف مهمة تحميل جديدة للطابور ويرجعها."""
        with self._queue_lock:
            self._job_counter += 1
            job_id = self._job_counter
        if format_code is None:
            quality_label = "تلقائي (أفضل جودة)"
            format_code = ("bestvideo[vcodec^=avc1]+bestaudio[ext=m4a]/"
                           "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best")
        job = {
            "id": job_id, "url": url, "quality": quality_label,
            "format_code": format_code, "status": "waiting", "progress": 0.0,
            "status_text": "في الانتظار", "attempts": 0, "title": url[:60],
            "error": "", "removed": False, "pause_event": threading.Event(),
        }
        with self._queue_lock:
            self.jobs.append(job)
        self._refresh_queue_ui()
        return job

    CONCURRENT_CHOICES = (1, 2, 3)

    def _concurrent_count(self):
        return self._concurrent_value if self._concurrent_value in self.CONCURRENT_CHOICES else 1

    def _queue_worker(self):
        """موزّع خلفي: يشغّل مهام منتظرة بالتوازي لحد العدد اللي اختاره
        المستخدم (الافتراضي 1 — واحدة ورا التانية زي قبل كده بالظبط)."""
        while True:
            to_start = []
            with self._queue_lock:
                slots = self._concurrent_count() - len(self._active_jobs)
                if slots > 0:
                    for job in self.jobs:
                        if slots <= 0:
                            break
                        if not job["removed"] and job["status"] == "waiting":
                            # نحجز المهمة فوراً عشان ما تتاخدش مرتين
                            job["status"] = "downloading"
                            job["status_text"] = "جاري التحميل..."
                            self._active_jobs.add(job["id"])
                            to_start.append(job)
                            slots -= 1
            for job in to_start:
                threading.Thread(target=self._run_job, args=(job,),
                                 daemon=True).start()
            time.sleep(0.3)

    def _run_job(self, job):
        with self._queue_lock:
            self._active_jobs.add(job["id"])
        job["attempts"] += 1
        job["status"] = "downloading"
        job["status_text"] = "جاري التحميل..."
        job["pause_event"].clear()
        self._refresh_queue_ui()
        # تحديد المهمة الشغالة في القايمة عشان أزرار الإيقاف/المتابعة تشتغل
        # عليها على طول — بس لو هي الوحيدة الشغالة، عشان التحديد ما يتنططش
        with self._queue_lock:
            only_active = len(self._active_jobs) == 1
        if only_active:
            self.root.after(0, lambda: self.queue_tree.selection_set(str(job["id"])))
        try:
            self._download_auto(job)
            if job["removed"]:
                return
            job["status"] = "done"
            job["progress"] = 100.0
            job["status_text"] = "اكتمل ✅"
            self.update_status(f"اكتمل: {job['title']}", 100)
        except _Paused:
            if job["removed"]:
                return
            job["status"] = "paused"
            job["status_text"] = "متوقف مؤقتاً ⏸"
            self.update_status("تم الإيقاف المؤقت", job["progress"])
        except Exception as e:
            if job["removed"]:
                return
            job["error"] = str(e)
            if job["attempts"] < self.MAX_ATTEMPTS:
                job["status"] = "retrying"
                job["status_text"] = f"إعادة محاولة ({job['attempts']}/{self.MAX_ATTEMPTS})..."
                self._refresh_queue_ui()
                # الانتظار قبل إعادة المحاولة في خيط جانبي عشان ما يحجزش
                # مكان تحميل متزامن على الفاضي
                def _requeue():
                    time.sleep(self.RETRY_DELAY)
                    if not job["removed"] and job["status"] == "retrying":
                        job["status"] = "waiting"
                        job["status_text"] = "في الانتظار"
                        self._refresh_queue_ui()
                threading.Thread(target=_requeue, daemon=True).start()
            else:
                job["status"] = "failed"
                job["status_text"] = f"فشل ❌: {str(e)[:60]}"
                self.update_status("فشل التحميل", job["progress"])
        finally:
            with self._queue_lock:
                self._active_jobs.discard(job["id"])
            self._refresh_queue_ui()

    def _set_job_progress(self, job, text, progress=None):
        job["status_text"] = text
        if progress is not None:
            job["progress"] = progress
        self.update_status(text, progress)
        self._refresh_queue_ui()

    def _refresh_queue_ui(self):
        """يجدول تحديث القايمة على خيط الواجهة — مع منع التزاحم."""
        if self._ui_refresh_pending:
            return
        self._ui_refresh_pending = True
        self.root.after(0, self._do_refresh_queue_ui)

    def _do_refresh_queue_ui(self):
        self._ui_refresh_pending = False
        try:
            selected = set(self.queue_tree.selection())
            for child in self.queue_tree.get_children():
                self.queue_tree.delete(child)
            with self._queue_lock:
                jobs = list(self.jobs)
            for job in jobs:
                if job["removed"]:
                    continue
                self.queue_tree.insert("", "end", iid=str(job["id"]),
                                       text=job["title"][:70],
                                       values=(job["status_text"],
                                               f"{job['progress']:.0f}%"))
            for iid in selected:
                if self.queue_tree.exists(iid):
                    self.queue_tree.selection_add(iid)
        except Exception:
            pass

    def toggle_queue(self):
        """تصغير/تكبير قايمة التحميلات — يخفي الجدول أو يظهره ويصغّر النافذة معاه.
        لو النافذة مكسّمة (maximized) مابنغيّرش حجمها عشان نحافظ على حالتها."""
        if self.queue_visible:
            self.queue_tree.pack_forget()
            self.queue_toggle_btn.config(text="🔼 تكبير القائمة")
            self.queue_visible = False
            if self.root.state() != "zoomed":
                self.root.geometry("700x380")
        else:
            self.queue_tree.pack(fill="both", expand=True)
            self.queue_toggle_btn.config(text="🔽 تصغير القائمة")
            self.queue_visible = True
            if self.root.state() != "zoomed":
                self.root.geometry("700x620")
        self._save_window_state()

    # --- حفظ واسترجاع حالة النافذة (الحجم، التكبير، إخفاء القايمة) ---
    # --- عدد أجزاء التحميل المتوازي ---
    PARTS_CHOICES = (4, 8, 16, 32)

    def _parts_count(self):
        """عدد الأجزاء اللي اختاره المستخدم (بيتقرأ من خيوط التحميل،
        فبنرجّع رقم محفوظ بدل ما نقرأ القائمة نفسها)."""
        return self._parts_value if self._parts_value in self.PARTS_CHOICES else 8

    def _on_parts_changed(self, event=None):
        try:
            self._parts_value = int(self.parts_combo.get())
        except (TypeError, ValueError):
            self._parts_value = 8
        # نحفظ الاختيار فوراً عشان يفضل موجود بعد قفل البرنامج وفتحه
        self._save_window_state()
        self.update_status(f"عدد أجزاء التحميل: {self._parts_value}", 0)

    SPEED_CHOICES = (0.0, 0.5, 1.0, 2.0, 5.0, 10.0)

    def _on_concurrent_changed(self, event=None):
        try:
            self._concurrent_value = int(self.concurrent_combo.get())
        except (TypeError, ValueError):
            self._concurrent_value = 1
        self._save_window_state()
        self.update_status(
            f"تحميلات في نفس الوقت: {self._concurrent_value} "
            "(بيتطبق على المهام الجديدة)", 0)

    def _set_speed_limit(self, value):
        """تثبيت حد السرعة من أي مكان (قائمة الملف أو صف الإعدادات)
        ومزامنة الاتنين مع بعض وحفظ الاختيار."""
        try:
            self._speed_limit_mbps = float(value)
        except (TypeError, ValueError):
            self._speed_limit_mbps = 0.0
        self._rate_limiter.set_rate(self._speed_limit_mbps * 1024 * 1024)
        if hasattr(self, "speed_combo"):
            self.speed_combo.set("بدون حد" if self._speed_limit_mbps == 0
                                 else f"{self._speed_limit_mbps:g}")
        if hasattr(self, "_speed_menu_var"):
            self._speed_menu_var.set(self._speed_limit_mbps)
        self._save_window_state()
        if self._speed_limit_mbps > 0:
            self.update_status(f"حد السرعة: {self._speed_limit_mbps:g} ميجا/ثانية", 0)
        else:
            self.update_status("حد السرعة: بدون حد", 0)

    def _on_speed_changed(self, event=None):
        text = self.speed_combo.get()
        try:
            value = 0.0 if text == "بدون حد" else float(text)
        except (TypeError, ValueError):
            value = 0.0
        self._set_speed_limit(value)

    def _on_categorize_changed(self):
        self._categorize = bool(self.categorize_var.get())
        self._save_window_state()
        self.update_status(
            "التصنيف التلقائي في مجلدات: شغال ✅" if self._categorize
            else "التصنيف التلقائي: مقفول — كل حاجة في مسار الحفظ", 0)

    def _state_path(self):
        return os.path.join(os.path.expanduser("~"), ".miniidm_state.json")

    def _load_window_state(self):
        try:
            with open(self._state_path(), "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_window_state(self):
        try:
            state = {
                "geometry": self.root.geometry(),
                "zoomed": self.root.state() == "zoomed",
                "queue_visible": self.queue_visible,
                "parts": self._parts_value,
                "concurrent": self._concurrent_value,
                "speed_limit_mbps": self._speed_limit_mbps,
                "categorize": self._categorize,
            }
            with open(self._state_path(), "w", encoding="utf-8") as f:
                json.dump(state, f)
        except Exception:
            pass

    def _apply_saved_state(self):
        saved = self._load_window_state()
        if not saved:
            return
        if saved.get("parts") in self.PARTS_CHOICES:
            self._parts_value = saved["parts"]
            self.parts_combo.set(str(self._parts_value))
        if saved.get("concurrent") in self.CONCURRENT_CHOICES:
            self._concurrent_value = saved["concurrent"]
            self.concurrent_combo.set(str(self._concurrent_value))
        if saved.get("speed_limit_mbps") in self.SPEED_CHOICES:
            self._speed_limit_mbps = float(saved["speed_limit_mbps"])
            self.speed_combo.set("بدون حد" if self._speed_limit_mbps == 0
                                 else f"{self._speed_limit_mbps:g}")
            if hasattr(self, "_speed_menu_var"):
                self._speed_menu_var.set(self._speed_limit_mbps)
            self._rate_limiter.set_rate(self._speed_limit_mbps * 1024 * 1024)
        if isinstance(saved.get("categorize"), bool):
            self._categorize = saved["categorize"]
            self.categorize_var.set(self._categorize)
        if saved.get("queue_visible") is False:
            self.queue_tree.pack_forget()
            self.queue_toggle_btn.config(text="🔼 تكبير القائمة")
            self.queue_visible = False
        if saved.get("zoomed"):
            try:
                self.root.state("zoomed")
            except Exception:
                pass
        elif saved.get("geometry"):
            try:
                self.root.geometry(saved["geometry"])
            except Exception:
                pass

    def _on_close(self):
        """قفل النافذة (X): لو فيه أيقونة ساعة، البرنامج يستخبى في الخلفية
        والاعتراض يفضل شغال — الإغلاق الحقيقي من قايمة الأيقونة."""
        self._save_window_state()
        if self._tray_icon is not None:
            self.root.withdraw()
            self.update_status("البرنامج شغال في الخلفية جنب الساعة — "
                               "دوس على الأيقونة عشان تفتحه")
            return
        self.root.destroy()

    def _exit_app(self):
        """إغلاق حقيقي للبرنامج (من قايمة أيقونة الساعة)."""
        self._save_window_state()
        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
            self._tray_icon = None
        self.root.destroy()

    # --- أيقونة جنب الساعة (System Tray) ---
    def _make_tray_image(self):
        """أيقونة بسيطة مرسومة بالكود: مربع أزرق وسهم تحميل أبيض."""
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([2, 2, 62, 62], radius=14, fill=(26, 115, 232, 255))
        # سهم لتحت
        d.rectangle([27, 12, 37, 36], fill=(255, 255, 255, 255))
        d.polygon([(18, 34), (46, 34), (32, 52)], fill=(255, 255, 255, 255))
        return img

    def _start_tray(self):
        if not _TRAY_AVAILABLE:
            return
        try:
            menu = pystray.Menu(
                pystray.MenuItem("فتح البرنامج", self._tray_open, default=True),
                pystray.MenuItem("إغلاق البرنامج", self._tray_exit),
            )
            # العنوان ASCII بس: بعض الأنظمة بتشفّر اسم الأيقونة latin-1
            # وبتقع مع العربي أو الشرطة الطويلة
            self._tray_icon = pystray.Icon(
                "mini-idm", self._make_tray_image(), "Mini IDM", menu)
            self._tray_icon.run_detached()
        except Exception:
            self._tray_icon = None

    def _tray_open(self, icon=None, item=None):
        # بيتنادى من خيط الأيقونة — نرجع لخيط الواجهة
        self.root.after(0, self._bring_to_front)

    def _tray_exit(self, icon=None, item=None):
        self.root.after(0, self._exit_app)

    # --- التشغيل التلقائي مع ويندوز ---
    _AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    _AUTOSTART_NAME = "Mini IDM"

    def _autostart_command(self):
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}" --tray'
        script = os.path.abspath(__file__)
        return f'"{sys.executable}" "{script}" --tray'

    def _autostart_enabled(self):
        if sys.platform != "win32":
            return False
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                self._AUTOSTART_KEY) as key:
                winreg.QueryValueEx(key, self._AUTOSTART_NAME)
            return True
        except Exception:
            return False

    def _toggle_autostart(self):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._AUTOSTART_KEY,
                                0, winreg.KEY_SET_VALUE) as key:
                if self.autostart_var.get():
                    winreg.SetValueEx(key, self._AUTOSTART_NAME, 0,
                                      winreg.REG_SZ, self._autostart_command())
                    self.update_status("التشغيل مع ويندوز: شغال ✅")
                else:
                    try:
                        winreg.DeleteValue(key, self._AUTOSTART_NAME)
                    except FileNotFoundError:
                        pass
                    self.update_status("التشغيل مع ويندوز: مقفول")
        except Exception:
            self.update_status("معرفتش أغيّر إعداد التشغيل مع ويندوز")
            self.autostart_var.set(self._autostart_enabled())

    # --- أزرار التحكم في القايمة ---
    def _selected_job(self):
        try:
            sel = self.queue_tree.selection()
            if not sel:
                return None
            job_id = int(sel[0])
        except Exception:
            return None
        with self._queue_lock:
            for job in self.jobs:
                if job["id"] == job_id:
                    return job
        return None

    def pause_selected(self):
        # من غير تحديد: يوقف التحميل الشغال حالياً
        job = self._selected_job() or self._active_job
        if not job:
            # مفيش تحميل شغال — نصفّر الشريط عشان مايبانش إن فيه تحميل ماشي
            self.update_status("مفيش تحميل شغال دلوقتي عشان يتوقف", 0)
            return
        if job["status"] == "downloading":
            job["pause_event"].set()
            self.update_status(f"جاري إيقاف التحميل: {job['title'][:40]}...", None)
        elif job["status"] == "waiting":
            job["status"] = "paused"
            job["status_text"] = "متوقف مؤقتاً ⏸"
            self._refresh_queue_ui()
        else:
            self.update_status("التحميل ده مش شغال دلوقتي", None)

    def resume_selected(self):
        # من غير تحديد: يكمّل أول تحميل متوقف
        job = self._selected_job()
        if not job:
            with self._queue_lock:
                for j in self.jobs:
                    if j["status"] == "paused":
                        job = j
                        break
        if not job:
            # مفيش تحميل متوقف — نصفّر الشريط عشان مايبانش إن فيه تحميل ماشي
            self.update_status("مفيش تحميل متوقف عشان يكمّل", 0)
            return
        if job["status"] in ("paused", "failed"):
            job["attempts"] = 0
            job["error"] = ""
            job["pause_event"].clear()
            job["status"] = "waiting"
            job["status_text"] = "في الانتظار"
            self._refresh_queue_ui()

    def retry_selected(self):
        self.resume_selected()

    def delete_selected(self):
        # من غير تحديد: يحذف التحميل الشغال حالياً، ولو مفيش يطلب تحديد صف
        job = self._selected_job() or self._active_job
        if not job:
            if not self.queue_visible:
                self.toggle_queue()
            self.update_status("حدد التحميل من القايمة الأول وبعدين دوس حذف", 0)
            return
        job["removed"] = True
        if job["status"] == "downloading":
            job["pause_event"].set()
        with self._queue_lock:
            self.jobs = [j for j in self.jobs if j is not job]
        self._refresh_queue_ui()
        self.update_status("تم حذف التحميل من القايمة", 0)

    def clear_finished(self):
        with self._queue_lock:
            before = len(self.jobs)
            self.jobs = [j for j in self.jobs
                         if j["status"] not in ("done", "failed")]
            removed = before - len(self.jobs)
        self._refresh_queue_ui()
        if removed:
            self.update_status(f"تم مسح {removed} من التحميلات المكتملة", 0)
        else:
            self.update_status("مفيش تحميلات مكتملة أو فاشلة عشان تتمسح", 0)

    # --- جلب الجودات (أي موقع فيديو مدعوم) ---
    def _format_size(self, size):
        """يحوّل حجم بالبايت لنص عربي مختصر: 'حوالي 245 ميجا'."""
        if not size or size <= 0:
            return "الحجم غير معروف"
        if size >= 1024 * 1024:
            return f"حوالي {size / 1024 / 1024:.0f} ميجا"
        if size >= 1024:
            return f"حوالي {size / 1024:.0f} كيلو"
        return f"حوالي {size} بايت"

    def _fetch_format_options(self, url):
        """يجلب الجودات المتاحة مع الحجم التقريبي لكل جودة.
        يرجع (عنوان الفيديو، قايمة خيارات) وكل خيار (التسمية، كود الصيغة، نص الحجم)،
        أو (None, None) لو فشل الجلب — وأعلى جودة أول واحدة في القايمة."""
        try:
            ydl_opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
            formats = info.get("formats", [])
            if not formats:
                return None, None

            # أفضل صوت m4a — حجمه بيتجمع مع كل جودة فيديو
            audio_size = 0
            for f in formats:
                if (f.get("vcodec") == "none" and f.get("acodec") != "none"
                        and f.get("ext") == "m4a"):
                    audio_size = max(audio_size,
                                     f.get("filesize") or f.get("filesize_approx") or 0)
            if not audio_size:
                for f in formats:
                    if f.get("vcodec") == "none" and f.get("acodec") != "none":
                        audio_size = max(audio_size,
                                         f.get("filesize") or f.get("filesize_approx") or 0)

            # أفضل نسخة فيديو لكل ارتفاع — نفضّل avc1 (mp4) زي ما كود الصيغة بيعمل
            by_height = {}
            for f in formats:
                if f.get("vcodec") != "none" and f.get("height"):
                    h = f["height"]
                    cur = by_height.get(h)
                    if cur is None:
                        by_height[h] = f
                        continue
                    cur_avc = (cur.get("vcodec") or "").startswith("avc1")
                    new_avc = (f.get("vcodec") or "").startswith("avc1")
                    if new_avc and not cur_avc:
                        by_height[h] = f
                    elif new_avc == cur_avc:
                        if ((f.get("filesize") or f.get("filesize_approx") or 0)
                                > (cur.get("filesize") or cur.get("filesize_approx") or 0)):
                            by_height[h] = f

            options = []
            for h in sorted(by_height, reverse=True):
                vf = by_height[h]
                vsize = vf.get("filesize") or vf.get("filesize_approx") or 0
                label = f"فيديو - {h}p"
                # اختيار صيغة فيديو وصوت متوافقة مع مشغل ويندوز وجميع الأجهزة
                code = (f"bestvideo[height<={h}][vcodec^=avc1]+bestaudio[ext=m4a]/"
                        f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
                        f"bestvideo[height<={h}]+bestaudio/best[height<={h}]")
                options.append((label, code, self._format_size(vsize + audio_size)))

            options.append(("صوت فقط (أفضل جودة)", "bestaudio[ext=m4a]/bestaudio/best",
                            self._format_size(audio_size)))
            return info.get("title", ""), options
        except Exception:
            return None, None

    def start_fetch_qualities(self):
        url = self.url_entry.get().strip()
        if not url:
            messagebox.showwarning("تنبيه", "الرجاء إدخال الرابط أولاً.")
            return
        if self._looks_like_direct_file(url):
            messagebox.showinfo("معلومة", "هذا رابط ملف مباشر، يمكنك الضغط على (بدء التحميل) مباشرة.")
            return

        self.fetch_btn.config(state="disabled")
        self.update_status("جاري جلب الجودات المتاحة...", 0)
        self._pending_fetch_url = url
        threading.Thread(target=self._fetch_media_qualities, args=(url,), daemon=True).start()

    def _fetch_media_qualities(self, url, show_error=True):
        title, options = self._fetch_format_options(url)
        # لو وصل رابط جديد أثناء الجلب، النتيجة دي بتاعة رابط قديم — نتجاهلها
        # عشان ما نعرضش جودات فيديو على رابط فيديو تاني
        if getattr(self, "_pending_fetch_url", None) != url:
            self.root.after(0, lambda: self.fetch_btn.config(state="normal"))
            return
        if not options:
            self.root.after(0, lambda: self.fetch_btn.config(state="normal"))
            if show_error:
                # المستخدم دوس "جلب الجودات" بنفسه — نوريه الخطأ في نافذة
                self.update_status("فشل في جلب الجودات")
                self.root.after(
                    0, lambda: messagebox.showerror(
                        "خطأ", "حدث خطأ أثناء جلب الجودات:\nتعذر الوصول للفيديو أو الموقع غير مدعوم"))
            else:
                # جلب أوتوماتيك من الإضافة: من غير نافذة خطأ — ممكن يكون
                # رابط ملف مباشر من غير امتداد (زي رابط ZIP من GitHub)،
                # والتحميل نفسه هيشتغل أول ما يدوس "بدء التحميل"
                def _clear_combo():
                    self.available_qualities.clear()
                    self._qualities_url = None
                    self.quality_combo["values"] = []
                    self.quality_combo.set("")
                self.root.after(0, _clear_combo)
                self.update_status("وصل رابط من المتصفح — دوس بدء التحميل", 0)
            return

        self.available_qualities.clear()
        display = []
        for label, code, size_text in options:
            shown = f"{label} — {size_text}"
            self.available_qualities[shown] = code
            display.append(shown)
        self._qualities_url = url

        def update_combo():
            self.quality_combo["values"] = display
            if display:
                self.quality_combo.current(0)
            self.fetch_btn.config(state="normal")
            self.update_status(f"تم جلب الجودات للفيديو: {title[:45]}...")

        self.root.after(0, update_combo)

    # --- نافذة اختيار الجودة (زي IDM) ---
    def _show_quality_dialog(self, url, title, options, on_pick):
        """نافذة منبثقة فيها الجودات مع الحجم التقريبي لكل واحدة — وأعلى جودة
        مختارة افتراضياً، فاللي عايزها يدوس تحميل على طول. لو اتقفلت من غير
        اختيار مبيتضافش أي تحميل."""
        if self._quality_dialog_open:
            return
        self._quality_dialog_open = True
        win = tk.Toplevel(self.root)
        win.title("اختر جودة التحميل")
        win.resizable(False, False)

        head = f"الفيديو: {title[:60]}" if title else "اختر جودة التحميل:"
        ttk.Label(win, text=head, wraplength=420).pack(padx=15, pady=(12, 5), anchor="w")
        ttk.Label(win, text="الجودة (مع الحجم التقريبي):").pack(padx=15, anchor="w")

        var = tk.StringVar(value=options[0][0])
        for label, _code, size_text in options:
            ttk.Radiobutton(win, text=f"{label} — {size_text}",
                            variable=var, value=label).pack(padx=20, anchor="w")

        def _close():
            self._quality_dialog_open = False
            win.destroy()

        def _confirm():
            picked = var.get()
            for label, code, _size in options:
                if label == picked:
                    on_pick(label, code)
                    break
            _close()

        btns = ttk.Frame(win)
        btns.pack(pady=12)
        ttk.Button(btns, text="⬇ تحميل", command=_confirm).pack(side="left", padx=5)
        ttk.Button(btns, text="إلغاء", command=_close).pack(side="left", padx=5)
        win.protocol("WM_DELETE_WINDOW", _close)
        win.transient(self.root)
        win.grab_set()
        win.wait_window()

    def _download_with_quality_dialog(self, url):
        """يجلب الجودات في خيط خلفي وبعدين يفتح نافذة الاختيار على الواجهة.
        لو الجلب فشل، بينزّل بأفضل جودة زي قبل كده بدل ما يسيب المستخدم معلّق."""
        title, options = self._fetch_format_options(url)

        def _after():
            self.download_btn.config(state="normal")
            if not options:
                self._new_job(url)
                self.update_status("تعذر جلب الجودات — جاري التحميل بأفضل جودة", 0)
                return
            self._show_quality_dialog(
                url, title, options,
                on_pick=lambda label, code: self._add_job_with_quality(url, title, options, label, code))

        self.root.after(0, _after)

    def _add_job_with_quality(self, url, title, options, label, code):
        """يضيف التحميل بالجودة اللي اختارها المستخدم من النافذة، ويثبّت الاختيار
        في قايمة الجودة عشان لو نزّل نفس الرابط تاني ميسألوش من جديد."""
        self.available_qualities.clear()
        display = []
        for lab, cod, size_text in options:
            shown = f"{lab} — {size_text}"
            self.available_qualities[shown] = cod
            display.append(shown)
        self._qualities_url = url
        self.quality_combo["values"] = display
        shown_picked = next((d for d in display if d.startswith(label + " — ")), label)
        self.quality_combo.set(shown_picked)
        self._new_job(url, label, code)
        self.url_entry.delete(0, tk.END)
        self.update_status(f"تمت الإضافة إلى الطابور: {label}", 0)

    # --- بدء التحميل (إضافة للطابور) ---
    def start_download(self):
        url = self.url_entry.get().strip()
        if not url:
            messagebox.showwarning("تنبيه", "الرجاء إدخال رابط التحميل.")
            return
        # الملف المباشر ملهوش جودة — يتحمل على طول
        if self._looks_like_direct_file(url):
            self._new_job(url)
            self.url_entry.delete(0, tk.END)
            self.update_status("تمت الإضافة إلى الطابور", 0)
            return
        # جودة مختارة بالفعل من "جلب الجودات" لنفس الرابط — نزّل على طول من غير سؤال
        quality_label = self.quality_combo.get()
        format_code = self.available_qualities.get(quality_label)
        if format_code is not None and self._qualities_url == url:
            self._new_job(url, quality_label, format_code)
            self.url_entry.delete(0, tk.END)
            self.update_status("تمت الإضافة إلى الطابور", 0)
            return
        # غير كده: نافذة اختيار الجودة زي IDM قبل ما التحميل يبدأ
        self.download_btn.config(state="disabled")
        self.update_status("جاري جلب الجودات المتاحة...", 0)
        threading.Thread(target=self._download_with_quality_dialog, args=(url,),
                         daemon=True).start()

    @staticmethod
    def _single_video_url(url):
        """رابط يوتيوب لفيديو واحد بس: نشيل منه قايمة التشغيل (list/index)
        عشان أداة التحميل ما تنزّلش فيديوهات القايمة أو القناة كلها
        ورا بعض — البرنامج بينزّل الفيديو اللي اخترته بس، زي ما اتفقنا
        إن تحميل القوائم الكاملة مش مطلوب دلوقتي."""
        try:
            parsed = urllib.parse.urlparse(url)
            host = (parsed.netloc or "").lower()
            if "youtube.com" not in host and "youtu.be" not in host:
                return url
            query = urllib.parse.parse_qs(parsed.query)
            if query.get("v"):
                return ("https://www.youtube.com/watch?v="
                        + urllib.parse.quote(query["v"][0]))
            # youtu.be/<id> و /shorts/<id> و /live/<id> فيديو واحد أصلاً —
            # نشيل أي باراميترات زيادة ونسيب الرابط نضيف
            if "youtu.be" in host or parsed.path.startswith(
                    ("/shorts/", "/live/", "/embed/")):
                return urllib.parse.urlunparse(
                    (parsed.scheme, parsed.netloc, parsed.path, "", "", ""))
            return url
        except Exception:
            return url

    @staticmethod
    def _is_playlist_or_channel_url(url):
        """رابط قايمة تشغيل أو قناة يوتيوب من غير فيديو محدد — ده مش
        فيديو واحد، وتحميله معناه تنزيل فيديوهات كتير ورا بعض."""
        try:
            parsed = urllib.parse.urlparse(url)
            host = (parsed.netloc or "").lower()
            if "youtube.com" not in host:
                return False
            if urllib.parse.parse_qs(parsed.query).get("v"):
                return False
            path = parsed.path.lower()
            return (path.startswith(("/playlist", "/@", "/channel/", "/c/",
                                     "/user/", "/results"))
                    or path.rstrip("/").endswith(("/videos", "/streams",
                                                  "/shorts", "/playlists")))
        except Exception:
            return False

    def _download_media(self, job):
        url = job["url"]
        if self._is_playlist_or_channel_url(url):
            raise RuntimeError(
                "الرابط ده رابط قايمة تشغيل أو قناة، مش فيديو واحد.\n"
                "افتح الفيديو نفسه في المتصفح وخد رابطه، أو دوس زرار "
                "التحميل فوق الفيديو وهو شغال.")
        url = self._single_video_url(url)
        selected_label = job["quality"]
        format_code = job["format_code"]
        ffmpeg_path = _find_ffmpeg()

        def progress_hook(d):
            # الإيقاف المؤقت: نرمي _Paused فتتوقف yt-dlp وتفضل الملفات الجزئية للاستئناف
            if job["pause_event"].is_set():
                raise _Paused()
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes", 0)
                # الفيديو والصوت بينزلوا ملفين ورا بعض — نوري اللي بينزل دلوقتي باسمه
                info = d.get("info_dict") or {}
                if info.get("title"):
                    job["title"] = info["title"][:60]
                kind = "الصوت" if info.get("vcodec") == "none" else "الفيديو"
                if total > 0:
                    percent = (downloaded / total) * 100
                    speed = d.get("_speed_str", "")
                    self._set_job_progress(
                        job, f"جاري تحميل {kind}: {percent:.1f}% | السرعة: {speed}", percent)
            elif d["status"] == "finished":
                # ملحوظة مهمة: دي بتتنده بعد كل ملف لوحده (الفيديو الأول وبعدين الصوت)،
                # مش معناها إن الدمج بدأ — فمنعملش حاجة هنا، والدمج الحقيقي
                # بيتعرف من pp_hook لما الـ Merger يبدأ فعلاً.
                pass

        def pp_hook(d):
            """يتنده لما معالج ما بعد التحميل يبدأ/يخلص — الدمج الحقيقي بس.
            حالة الدمج لكل مهمة لوحدها عشان التحميلات المتزامنة ما تلخبطش بعض."""
            if d.get("postprocessor") == "Merger":
                if d.get("status") == "started":
                    job["_merging"] = True
                    job["_merge_start"] = time.time()
                    self._set_job_progress(job, "جاري دمج الصوت والصورة...", 100)
                    threading.Thread(target=self._merge_status_loop, args=(job,),
                                     daemon=True).start()
                elif d.get("status") == "finished":
                    job["_merging"] = False

        # مجلد التصنيف: فيديو، أو صوت لو الاختيار صوت فقط
        media_kind = "صوت" if (selected_label or "").startswith("صوت فقط") else "فيديو"
        out_dir = self._target_dir(media_kind=media_kind)
        # حد السرعة للميديا بيروح لـ yt-dlp نفسه
        ratelimit = int(self._speed_limit_mbps * 1024 * 1024) \
            if self._speed_limit_mbps > 0 else None

        try:
            if ffmpeg_path:
                # المسار العادي: فيديو وصوت منفصلين ثم دمج بـ ffmpeg (مثبّت أو مضمّن مع البرنامج)
                ydl_opts = {
                    "format": format_code,
                    "outtmpl": os.path.join(out_dir, "%(title)s.%(ext)s"),
                    "progress_hooks": [progress_hook],
                    "postprocessor_hooks": [pp_hook],
                    "merge_output_format": "mp4",
                    # فيديو واحد بس — من غير ده، رابط فيه قايمة تشغيل
                    # بينزّل فيديوهات القايمة/القناة كلها ورا بعض
                    "noplaylist": True,
                    "concurrent_fragment_downloads": self._parts_count(),
                    "ffmpeg_location": ffmpeg_path,
                    # الدمج بنسخ المسارات زي ما هي (من غير تحويل الصوت) — أسرع بكتير،
                    # والصوت أصلاً AAC (m4a) في أغلب فيديوهات يوتيوب
                    "postprocessor_args": {
                        "merger": ["-c:v", "copy", "-c:a", "copy"]
                    },
                    "quiet": True,
                }
                if ratelimit:
                    ydl_opts["ratelimit"] = ratelimit
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([url])
            else:
                # مفيش ffmpeg: جرّب النسخة الجاهزة (صوت+صورة في ملف واحد) بدون دمج
                if selected_label.startswith("صوت فقط"):
                    ready_format = "bestaudio[ext=m4a]/bestaudio/best"
                else:
                    height = 720
                    m = re.search(r"(\d+)p", selected_label or "")
                    if m:
                        try:
                            height = int(m.group(1))
                        except Exception:
                            height = 720
                    ready_format = f"best[height<={height}][ext=mp4]/best[height<={height}]/best"
                ydl_opts = {
                    "format": ready_format,
                    "outtmpl": os.path.join(out_dir, "%(title)s.%(ext)s"),
                    "progress_hooks": [progress_hook],
                    "noplaylist": True,  # فيديو واحد بس، مش القايمة كلها
                    "quiet": True,
                }
                if ratelimit:
                    ydl_opts["ratelimit"] = ratelimit
                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        ydl.download([url])
                except _Paused:
                    raise
                except Exception:
                    raise RuntimeError(
                        "مفيش ffmpeg مثبّت، والفيديو ده مفيهوش نسخة جاهزة (صوت+صورة مع بعض).\n"
                        "ثبّت ffmpeg بالأمر: winget install Gyan.FFmpeg"
                    )
        finally:
            job["_merging"] = False

    def _merge_status_loop(self, job=None):
        """يحدّث سطر الحالة كل ثانيتين بوقت الدمج المنقضي لحد ما الدمج يخلص."""
        while job is not None and job.get("_merging"):
            elapsed = int(time.time() - job.get("_merge_start", time.time()))
            text = f"جاري دمج الصوت والصورة... (مرّت {elapsed} ثانية)"
            self._set_job_progress(job, text, 100)
            time.sleep(2)

    # أصغر قطعة قابلة للتقسيم في التحميل الديناميكي — أصغر من كده
    # الاتصال اللي شغال عليها يكمّلها لوحده من غير مساعدة
    MIN_SEGMENT = 1024 * 1024

    def _direct_filename(self, url, info):
        """اسم الملف النهائي: من Content-Disposition لو السيرفر بعته،
        وإلا من آخر الرابط (بعد التحويلات)، منضّف ومفكوك الترميز."""
        filename = (info or {}).get("filename")
        if not filename:
            final_url = (info or {}).get("final_url") or url
            path = urllib.parse.urlparse(final_url).path
            filename = _sanitize_filename(path.rstrip("/").split("/")[-1])
        # اسم من غير امتداد ونوع المحتوى معروف — نلزق الامتداد الصح
        if "." not in filename:
            ext = self._CONTENT_TYPE_EXT.get((info or {}).get("content_type", ""))
            if ext:
                filename += ext
        return filename

    def _download_direct_file(self, job, num_threads=None):
        """تحميل ملف مباشر بتقسيم ديناميكي زي IDM، مع استئناف وإيقاف مؤقت.
        التحميل بيروح لملف .part وملف حالة جانبي، والاسم النهائي ما بيظهرش
        غير لما الملف يكتمل فعلاً — فمفيش ملف ناقص بيبان كأنه كامل."""
        if num_threads is None:
            num_threads = self._parts_count()
        url = job["url"]
        info = job.pop("_probe", None) or self._head_info(url) or {}
        total_size = int(info.get("total_size") or 0)
        accept_ranges = bool(info.get("accept_ranges"))
        content_type = info.get("content_type", "")

        filename = self._direct_filename(url, info)
        folder = self._target_dir(filename, content_type)
        filepath = os.path.join(folder, filename)
        # توافق مع النسخ القديمة: لو فيه جزء ناقص في مسار الحفظ نفسه
        # (قبل التصنيف) نكمّل عليه بدل ما نبدأ من الصفر في مجلد التصنيف.
        # ملف كامل قديم في مسار الحفظ ما يوقفش تحميل جديد لنفس الاسم —
        # اللي على السيرفر ممكن يكون نسخة أحدث (زي ZIP المشروع من GitHub).
        if folder != self.save_path:
            root_path = os.path.join(self.save_path, filename)
            root_partial = os.path.exists(root_path + ".part") or (
                os.path.exists(root_path) and total_size > 0
                and 0 < os.path.getsize(root_path) < total_size)
            if (not os.path.exists(filepath)
                    and not os.path.exists(filepath + ".part")
                    and root_partial):
                filepath = root_path

        existing = os.path.getsize(filepath) if os.path.exists(filepath) else 0
        if existing > 0 and (total_size == 0 or existing >= total_size) \
                and not os.path.exists(filepath + ".part"):
            # فيه ملف كامل بنفس الاسم في مجلد الهدف — ما نقولش "اكتمل"
            # من غير ما ننزّل، عشان النسخة الجديدة ممكن تختلف عن القديمة.
            # ننزّل باسم مرقّم زي المتصفح: name (1).ext
            stem, ext = os.path.splitext(filepath)
            counter = 1
            while os.path.exists(f"{stem} ({counter}){ext}") \
                    or os.path.exists(f"{stem} ({counter}){ext}.part"):
                counter += 1
            filepath = f"{stem} ({counter}){ext}"
            existing = 0
        job["title"] = os.path.basename(filepath)
        job["filepath"] = filepath
        if existing > 0 and total_size > 0 and accept_ranges:
            # ملف نهائي ناقص من نسخة قديمة — نكمّله بخيط واحد زي قبل كده
            self._download_single_thread(job, filepath, start_from=existing,
                                         total_size=total_size, use_part=False)
            return

        if not accept_ranges or total_size < self.MIN_SEGMENT:
            self._download_single_thread(job, filepath, total_size=total_size,
                                         accept_ranges=accept_ranges)
            return

        try:
            self._download_dynamic(job, filepath, total_size, num_threads)
        except RuntimeError as e:
            if str(e) == "no-range":
                self._set_job_progress(
                    job, "السيرفر لا يدعم التحميل المتعدد، جاري التحميل العادي...", 0)
                self._download_single_thread(job, filepath, total_size=total_size,
                                             accept_ranges=False)
                return
            raise

    def _download_dynamic(self, job, filepath, total_size, num_threads):
        """تقسيم ديناميكي (سرقة شغل): كل اتصال بينزّل قطعة، ولما يخلصها
        يدور على أكبر جزء باقي عند غيره ويقسمه نصين ويشتغل على النص التاني.
        الحالة بتتحفظ في ملف جانبي فالإيقاف/القفل ما يضيّعش اللي نزل."""
        url = job["url"]
        part_path = filepath + ".part"
        state_path = part_path + ".json"
        lock = threading.Lock()
        abort = threading.Event()
        job["_steals"] = 0

        # --- استرجاع الحالة أو بداية جديدة ---
        segments = None
        if os.path.exists(part_path) and os.path.exists(state_path):
            try:
                with open(state_path, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if (saved.get("url") == url
                        and int(saved.get("total") or 0) == total_size
                        and os.path.getsize(part_path) == total_size):
                    segments = [{"start": int(s[0]), "pos": int(s[1]),
                                 "end": int(s[2]), "owner": None}
                                for s in saved["segments"]]
                    # تحقق سريع: القطع بتغطي الملف كله من غير فجوات/تداخل
                    segments.sort(key=lambda s: s["start"])
                    expect = 0
                    for seg in segments:
                        if seg["start"] != expect or not (seg["start"] <= seg["pos"] <= seg["end"] + 1):
                            raise ValueError("حالة تالفة")
                        expect = seg["end"] + 1
                    if expect != total_size:
                        raise ValueError("حالة تالفة")
            except Exception:
                segments = None
        if segments is None:
            # جزء قديم نازل بالترتيب (أصغر من الحجم الكلي ومن غير حالة):
            # نعتبر اللي نزل سليم ونكمّل من بعده بدل ما نرميه
            sequential = 0
            if os.path.exists(part_path):
                size = os.path.getsize(part_path)
                if 0 < size < total_size:
                    sequential = size
            with open(part_path, "r+b" if sequential else "wb") as f:
                f.truncate(total_size)
            if sequential:
                segments = [{"start": 0, "pos": sequential, "end": sequential - 1,
                             "owner": None},
                            {"start": sequential, "pos": sequential,
                             "end": total_size - 1, "owner": None}]
            else:
                # تقسيمة أولية متساوية، من غير ما القطعة تصغر عن الحد الأدنى
                count = max(1, min(num_threads, total_size // self.MIN_SEGMENT))
                chunk = total_size // count
                segments = []
                for i in range(count):
                    start = i * chunk
                    end = total_size - 1 if i == count - 1 else start + chunk - 1
                    segments.append({"start": start, "pos": start, "end": end,
                                     "owner": None})

        downloaded = sum(seg["pos"] - seg["start"] for seg in segments)
        last_save = [0.0]
        last_progress = [0.0]

        def save_state(force=False):
            now = time.monotonic()
            if not force and now - last_save[0] < 1.0:
                return
            last_save[0] = now
            try:
                tmp = state_path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"url": url, "total": total_size,
                               "segments": [[s["start"], s["pos"], s["end"]]
                                            for s in segments]}, f)
                os.replace(tmp, state_path)
            except Exception:
                pass

        def report_progress():
            now = time.monotonic()
            if now - last_progress[0] < 0.25 and downloaded < total_size:
                return
            last_progress[0] = now
            percent = (downloaded / total_size) * 100 if total_size else 0
            self._set_job_progress(
                job,
                f"تحميل متعدد ({num_threads} أجزاء): {percent:.1f}% "
                f"({downloaded // 1024} KB / {total_size // 1024} KB)",
                percent)

        def claim_segment(worker_id):
            """ياخد قطعة للشغل: قطعة فاضية الأول، وإلا يقسم أكبر جزء باقي
            عند اتصال تاني نصين وياخد النص التاني (سرقة شغل زي IDM)."""
            with lock:
                for seg in segments:
                    if seg["owner"] is None and seg["pos"] <= seg["end"]:
                        seg["owner"] = worker_id
                        return seg
                victim = None
                victim_remaining = 0
                for seg in segments:
                    if seg["owner"] is None or seg["owner"] == worker_id:
                        continue
                    remaining = seg["end"] - seg["pos"] + 1
                    if remaining > victim_remaining:
                        victim = seg
                        victim_remaining = remaining
                if victim is not None and victim_remaining >= 2 * self.MIN_SEGMENT:
                    new_start = victim["pos"] + victim_remaining // 2
                    stolen = {"start": new_start, "pos": new_start,
                              "end": victim["end"], "owner": worker_id}
                    victim["end"] = new_start - 1
                    segments.append(stolen)
                    job["_steals"] = job.get("_steals", 0) + 1
                    save_state(force=True)
                    return stolen
                return None

        def download_segment(seg, handle):
            """ينزّل قطعة واحدة من موضعها الحالي لنهايتها (النهاية ممكن
            تصغر أثناء الشغل لو اتصال تاني سرق النص التاني)."""
            nonlocal downloaded
            attempts = 0
            while True:
                with lock:
                    start, end = seg["pos"], seg["end"]
                if start > end:
                    return
                try:
                    response = requests.get(
                        url, headers={"Range": f"bytes={start}-{end}"},
                        stream=True, timeout=20)
                    try:
                        if response.status_code == 200:
                            abort.set()
                            raise RuntimeError("no-range")
                        response.raise_for_status()
                        if response.status_code != 206:
                            raise RuntimeError(f"رد غير متوقع من السيرفر: {response.status_code}")
                        for data in response.iter_content(chunk_size=65536):
                            if job["pause_event"].is_set():
                                raise _Paused()
                            if abort.is_set():
                                raise RuntimeError("no-range")
                            if not data:
                                continue
                            with lock:
                                allowed = seg["end"] - seg["pos"] + 1
                                if allowed <= 0:
                                    return
                                if len(data) > allowed:
                                    data = data[:allowed]
                                pos = seg["pos"]
                            self._rate_limiter.acquire(len(data), job["pause_event"])
                            handle.seek(pos)
                            handle.write(data)
                            handle.flush()
                            with lock:
                                seg["pos"] = pos + len(data)
                                downloaded += len(data)
                                save_state()
                            report_progress()
                        with lock:
                            if seg["pos"] <= seg["end"]:
                                # الاتصال قفل قبل ما القطعة تخلص — نعيد من موضعنا
                                raise requests.ConnectionError("الاتصال قفل بدري")
                        return
                    finally:
                        response.close()
                except (_Paused, RuntimeError):
                    raise
                except Exception:
                    attempts += 1
                    if attempts >= 3 or job["pause_event"].is_set():
                        raise
                    time.sleep(1)

        def worker(worker_id):
            with open(part_path, "r+b") as handle:
                while True:
                    if job["pause_event"].is_set():
                        raise _Paused()
                    if abort.is_set():
                        raise RuntimeError("no-range")
                    seg = claim_segment(worker_id)
                    if seg is None:
                        return
                    try:
                        download_segment(seg, handle)
                    finally:
                        with lock:
                            seg["owner"] = None
                            save_state()

        save_state(force=True)
        report_progress()
        try:
            with ThreadPoolExecutor(max_workers=num_threads) as executor:
                futures = [executor.submit(worker, i) for i in range(num_threads)]
                for future in futures:
                    future.result()
        except BaseException:
            with lock:
                save_state(force=True)
            raise

        with lock:
            complete = all(seg["pos"] > seg["end"] for seg in segments)
            save_state(force=True)
        if not complete or downloaded < total_size:
            raise RuntimeError("التحميل ما اكتملش — جرّب إعادة المحاولة")
        # اكتمل فعلاً: دلوقتي بس ياخد الاسم النهائي
        os.replace(part_path, filepath)
        try:
            os.remove(state_path)
        except Exception:
            pass
        job["progress"] = 100.0
        report_progress()

    def _download_single_thread(self, job, filepath, start_from=0, total_size=0,
                                use_part=True, accept_ranges=True):
        """تحميل بخيط واحد. عادة بيروح لملف .part ويتنقل للاسم النهائي عند
        الاكتمال، وبيستأنف من حجم الـ .part لو السيرفر بيدعم Range.
        use_part=False للملف النهائي الناقص من نسخة قديمة (تكميل في مكانه)."""
        part_path = filepath + ".part" if use_part else filepath
        if use_part and start_from == 0 and accept_ranges \
                and os.path.exists(part_path):
            size = os.path.getsize(part_path)
            # جزء أصغر من الحجم الكلي = تحميل متسلسل وقف في النص — نكمّل منه.
            # جزء بحجم الملف كله من غير حالة = فراغات محتملة، ما نثقش فيه.
            if 0 < size and (total_size == 0 or size < total_size):
                start_from = size
            elif total_size and size >= total_size:
                start_from = 0

        headers = {}
        if start_from > 0:
            headers["Range"] = f"bytes={start_from}-"
        response = requests.get(job["url"], headers=headers, stream=True, timeout=15)
        try:
            if start_from > 0 and response.status_code != 206:
                # السيرفر تجاهل الـ Range وبعت الملف كامل — نبدأ من الأول
                response.close()
                return self._download_single_thread(
                    job, filepath, start_from=0, total_size=total_size,
                    use_part=use_part, accept_ranges=False)
            response.raise_for_status()
            remaining = int(response.headers.get("content-length", 0) or 0)
            total = total_size or (start_from + remaining if remaining else 0)
            downloaded_size = start_from
            last_progress = 0.0

            mode = "ab" if start_from > 0 else "wb"
            with open(part_path, mode) as file:
                for chunk in response.iter_content(chunk_size=65536):
                    if job["pause_event"].is_set():
                        raise _Paused()
                    if chunk:
                        self._rate_limiter.acquire(len(chunk), job["pause_event"])
                        file.write(chunk)
                        downloaded_size += len(chunk)
                        now = time.monotonic()
                        if total > 0 and (now - last_progress >= 0.25
                                          or downloaded_size >= total):
                            last_progress = now
                            percent = (downloaded_size / total) * 100
                            self._set_job_progress(
                                job, f"جاري التحميل: {percent:.1f}%", percent)
        finally:
            try:
                response.close()
            except Exception:
                pass
        if use_part:
            # اكتمل: ياخد الاسم النهائي، وملف الحالة لو موجود يتمسح
            os.replace(part_path, filepath)
            try:
                os.remove(part_path + ".json")
            except Exception:
                pass
        job["progress"] = 100.0


def _already_running():
    """لو نسخة تانية من البرنامج شغالة (في الخلفية جنب الساعة)،
    نظهر نافذتها ونرجع True عشان النسخة دي تقفل على طول."""
    try:
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:8765/ping",
                                    timeout=1) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("ok") and data.get("app") == "Mini IDM":
            try:
                urllib.request.urlopen("http://127.0.0.1:8765/show",
                                       timeout=1).read()
            except Exception:
                pass
            return True
    except Exception:
        pass
    return False


if __name__ == "__main__":
    if _already_running():
        sys.exit(0)
    root = tk.Tk()
    app = DownloadManagerApp(root)
    root.mainloop()
    # ضمان إن العملية تقفل فعلاً حتى لو خيط مكتبة (أيقونة الساعة) علّق —
    # حالة النافذة اتحفظت قبل القفل، والتحميلات الجزئية بتتكمل بعدين
    os._exit(0)

# -*- mode: python ; coding: utf-8 -*-
# PyInstaller build definition for Mini IDM (downloader.py).
# Build with:  build.bat   (or:  py -m PyInstaller --noconfirm --clean downloader.spec)
# If ffmpeg.exe is in this folder it gets packed INSIDE the exe,
# so the exe merges sound+video on any PC without an ffmpeg install.
# (downloader.py already looks for a bundled ffmpeg next to the exe
#  and inside the PyInstaller bundle folder, so no extra setup needed.)
import os
import sys

block_cipher = None

# pystray (أيقونة جنب الساعة) بيحمّل الـ backend بتاعه ديناميكياً،
# فبنقوله لـ PyInstaller صراحة حسب نظام التشغيل اللي بيتبنى عليه
_hiddenimports = []
if sys.platform == 'win32':
    _hiddenimports = ['pystray._win32']
elif sys.platform == 'darwin':
    _hiddenimports = ['pystray._darwin']
else:
    _hiddenimports = ['pystray._xorg']

# Bundle ffmpeg if present: ffmpeg.exe on Windows, ffmpeg on Linux/macOS
ffmpeg_binaries = []
for _ffmpeg_name in ('ffmpeg.exe', 'ffmpeg'):
    if os.path.exists(os.path.join(os.getcwd(), _ffmpeg_name)):
        ffmpeg_binaries = [(_ffmpeg_name, '.')]
        break

a = Analysis(
    ['downloader.py'],
    pathex=[],
    binaries=ffmpeg_binaries,
    datas=[],
    hiddenimports=_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='MiniIDM',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

; ============================================================
; Mini IDM installer — Setup.exe زي برامج ويندوز العادية (IDM)
; ============================================================
; الخطوات (على جهاز ويندوز):
;   1) شغّل build.bat الأول -> يطلع dist\MiniIDM.exe
;   2) ثبّت Inno Setup 6 (مجاني) من https://jrsoftware.org/isdl.php
;   3) افتح الملف ده في Inno Setup Compiler واضغط Compile (Ctrl+F9)
;   4) المثبّت هيطلع في مجلد "installer": MiniIDM-Setup.exe
; ثبّته زي أي برنامج: معالج تثبيت، مجلد Program Files،
; أيقونة على سطح المكتب، وإلغاء تثبيت من لوحة التحكم.
; المثبّت بيحط مع البرنامج مجلد الإضافة (extension) في نفس
; مكان التثبيت، عشان بعد التثبيت تحمّل الإضافة من
; chrome://extensions أو brave://extensions باختيار مجلد
; extension اللي جوه مجلد البرنامج.
; ============================================================

#define MyAppName "Mini IDM"
#define MyAppVersion "1.0"
#define MyAppPublisher "Ayman Khalil"
#define MyAppExeName "MiniIDM.exe"

[Setup]
AppId={{6e71fda0-cba6-4813-b295-756e8538b714}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
OutputDir=installer
OutputBaseFilename=MiniIDM-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
; مجلد إضافة المتصفح (Chrome و Brave) — يتركّب مع البرنامج
Source: "extension\*"; DestDir: "{app}\extension"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

# Mini IDM — مدير تحميل بسيط وسريع

برنامج تحميل للفيديوهات والملفات المباشرة من تطوير **أيمن خليل**، بواجهة عربية سهلة، وإضافة متصفح تعترض التحميلات زي برامج التحميل المعروفة — بس خفيف ومجاني.

## المميزات

- **اختيار الجودة قبل التحميل**: البرنامج بيجيب الجودات المتاحة مع الحجم التقريبي لكل جودة، وانت تختار وتدوس «⬇ بدء التحميل» بنفسك — مفيش تحميل بيبدأ لوحده.
- **تقسيم ديناميكي زي IDM**: الملف بيتنزّل على أجزاء متوازية (إعداد «عدد الأجزاء» 4 / 8 / 16 / 32، الافتراضي 8)، والاتصال اللي يخلّص جزؤه بيساعد أبطأ جزء باقي بدل ما يقعد فاضي، فجزء بطيء واحد ما يأخّرش التحميل كله.
- **أنواع ملفات شاملة**: ملفات مضغوطة (zip وrar و7z وغيرها)، برامج ومثبّتات (exe وmsi وملفات مايكروسوفت msix وappx وcab)، فيديو وصوت ومستندات وصور — وحتى لو الرابط مافيهوش امتداد، البرنامج بيسأل السيرفر عن نوع الملف واسمه الصح.
- **تصنيف تلقائي في مجلدات**: الملفات بتتوزع لوحدها تحت مسار الحفظ على مجلدات: مضغوط / برامج / فيديو / صوت / مستندات / صور، وتقدر تقفل التصنيف من اختيار واحد في البرنامج.
- **تحميلات في نفس الوقت وحد سرعة**: اختار 1 أو 2 أو 3 تحميلات بالتوازي، وحدّد حد أقصى للسرعة لو عايز التحميل ما يخنقش التصفح.
- **إضافة متصفح** لـ Google Chrome و Brave: زرار تحميل فوق الفيديوهات، وزرار صغير جنب روابط الملفات المباشرة، واعتراض تلقائي لتحميلات المتصفح — بما فيها زرار Download في صفحة متجر مايكروسوفت على الويب.
- **فيديو واحد بس من أي قائمة**: لو فتحت فيديو من قائمة تشغيل، بينزل الفيديو اللي اخترته لوحده، مش القائمة كلها.
- **قائمة تحميلات** فيها إيقاف مؤقت واستئناف من مكان ما وقف بالظبط، وحذف، ومسح المكتمل، وفتح مجلد التحميل نفسه. ولو فيه ملف قديم بنفس الاسم، النسخة الجديدة بتنزل باسم مرقّم بدل ما تتلخبط مع القديمة.
- **بيقعد جنب الساعة**: قفل النافذة بيخبي البرنامج جنب الساعة والاعتراض من المتصفح يفضل شغال، مع اختيار «🚀 تشغيل مع ويندوز».
- **يدعم مواقع كتير** للفيديو (منها يوتيوب) بفضل مكتبة yt-dlp، ويدمج الصوت والصورة تلقائياً بـ ffmpeg.
- بيحفظ إعداداتك وحالة النافذة وقائمة التحميلات ويرجعها زي ما كانت.

## التثبيت على ويندوز

1. شغّل ملف `MiniIDM-Setup` وامشِ مع المعالج: Next ← Next ← Install ← Finish.
2. لو ظهرت شاشة ويندوز الزرقاء (SmartScreen) دوس **More info** ثم **Run anyway** — ده طبيعي لأن البرنامج جديد ولسه مالوش شهادة ناشر.
3. مش محتاج Python ولا أي حاجة تانية، البرنامج بيفتح لوحده بعد التثبيت.

### تركيب إضافة المتصفح (مرة واحدة)

1. افتح `chrome://extensions` (وفي Brave: `brave://extensions`).
2. فعّل **Developer mode** (وضع المطوّر) من فوق على اليمين.
3. دوس **Load unpacked** واختار المجلد: `C:\Program Files\Mini IDM\extension`
4. ما تنقلش مجلد `extension` من مكانه بعد التركيب، لأن المتصفح بيقرأ الإضافة منه. وعند تحديث الإضافة استبدل الملفات جوه نفس المجلد واعمل Reload من صفحة الإضافات.

> ملحوظة: الاعتراض من المتصفح بيشتغل والبرنامج شغال (حتى لو مستخبي جنب الساعة). لو البرنامج مقفول تماماً، المتصفح هينزّل عادي بنفسه ومفيش حاجة هتضيع.

## الاستخدام

- دوس تحميل على أي فيديو أو ملف في المتصفح، وMini IDM هيفتح والرابط جاهز فيه — اختار الجودة ودوس «⬇ بدء التحميل».
- أو الصق أي رابط بنفسك في البرنامج، ودوس «جلب الجودات»، واختار الجودة، وابدأ التحميل.
- الإغلاق الكامل للبرنامج: كليك يمين على أيقونته جنب الساعة ثم «إغلاق البرنامج».

## ملحوظات

- التحميلات من جوه تطبيق متجر مايكروسوفت نفسه ما بتتمسكش (زي IDM الأصلي)، لكن زرار Download في صفحة المتجر على الويب والروابط المباشرة لملفات msix وappx بتتحمل عادي.
- بعض المواقع المحمية (DRM) أو غير المدعومة من yt-dlp ممكن التحميل منها يفشل.
- أحجام الجودات المعروضة تقريبية، والحجم النهائي ممكن يختلف حاجة بسيطة.

## التشغيل من المصدر / لينكس

- يحتاج Python، ثم: `pip install requests yt-dlp` وتثبيت ffmpeg.
- على لينكس يوجد سكربت `build.sh` لبناء ملف تنفيذي واحد.
- لبناء نسخة ويندوز: شغّل `build.bat`، ولعمل ملف التثبيت افتح `installer.iss` في Inno Setup 6 ودوس Compile.

---

**Mini IDM** — من تطوير أيمن خليل ❤️
