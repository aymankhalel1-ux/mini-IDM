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
import urllib.request
from tkinter import ttk, filedialog, messagebox
from concurrent.futures import ThreadPoolExecutor
import requests
import yt_dlp


# --- مراقبة الحافظة (زي IDM): نعرف الرابط اللي يستاهل تحميل ---
_MEDIA_EXT = (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".flv", ".ts",
              ".mp3", ".m4a", ".flac", ".wav", ".ogg", ".aac",
              ".zip", ".rar", ".7z", ".tar", ".gz", ".iso", ".apk", ".exe", ".msi",
              ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
              ".png", ".jpg", ".jpeg", ".gif", ".webp")
_VIDEO_HOSTS = ("youtube.com", "youtu.be", "vimeo.com", "dailymotion.com",
                "facebook.com", "fb.watch", "instagram.com", "tiktok.com",
                "twitter.com", "x.com", "twitch.tv", "soundcloud.com",
                "shahid.net", "anime4up", "mycima", "arabseed", "yallashoot")


def _looks_downloadable(url):
    """هل الرابط ده فيديو/ملف يستاهل إننا نقترحه؟ (بنتجاهل صفحات عادية)"""
    try:
        u = urllib.parse.urlparse((url or "").strip())
    except Exception:
        return False
    if u.scheme not in ("http", "https") or not u.netloc:
        return False
    host = u.netloc.lower()
    path = (u.path or "").lower()
    if any(path.endswith(ext) for ext in _MEDIA_EXT):
        return True
    if any(h in host for h in _VIDEO_HOSTS):
        return True
    q = (u.query or "").lower()
    if "download" in q and len(q) > 10:
        return True
    return False


# --- تصنيف التحميلات في مجلدات حسب النوع (زي IDM) ---
_CATEGORIES = (
    ("فيديو", (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".flv", ".ts",
               ".wmv", ".mpg", ".mpeg", ".3gp", ".ogv")),
    ("صوت", (".mp3", ".m4a", ".flac", ".wav", ".ogg", ".aac", ".opus", ".wma")),
    ("مضغوط", (".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso", ".cab")),
    ("برامج", (".exe", ".msi", ".apk", ".dmg", ".pkg", ".deb", ".rpm")),
    ("مستندات", (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
                 ".txt", ".csv", ".epub", ".rtf")),
    ("صور", (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".heic")),
)


def _category_for(filename):
    """اسم مجلد التصنيف حسب امتداد الملف."""
    ext = os.path.splitext(filename or "")[1].lower()
    for name, exts in _CATEGORIES:
        if ext in exts:
            return name
    return "ملفات أخرى"


class _TrayIcon:
    """أيقونة البرنامج جنب الساعة على ويندوز — ctypes بس، من غير مكتبات خارجية."""

    TRAY_MSG = 0x8000 + 20
    IDI_APPLICATION = 32512
    NIM_ADD, NIM_DELETE = 0, 2
    NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x1, 0x2, 0x4
    WM_LBUTTONUP, WM_RBUTTONUP, WM_LBUTTONDBLCLK = 0x0202, 0x0205, 0x0203
    IMAGE_ICON = 1
    LR_LOADFROMFILE, LR_DEFAULTSIZE = 0x0010, 0x0040
    MF_STRING = 0x0
    TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x0002, 0x0100

    def __init__(self, app, icon_path, tooltip="Mini IDM"):
        self.app = app
        self.icon_path = icon_path or ""
        self.tooltip = tooltip
        self.hwnd = None
        self._ready = False
        self._stop = False
        self._nid = None
        self._keep = []

    def start(self):
        if os.name != "nt":
            return False
        try:
            threading.Thread(target=self._run, daemon=True).start()
        except Exception:
            return False
        for _ in range(40):
            if self._ready:
                return True
            time.sleep(0.05)
        return False

    def stop(self):
        self._stop = True
        try:
            if self._nid is not None:
                import ctypes
                ctypes.windll.shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(self._nid))
        except Exception:
            pass
        try:
            if self.hwnd:
                import ctypes
                ctypes.windll.user32.PostMessageW(self.hwnd, 0x0010, 0, 0)
        except Exception:
            pass

    def _call(self, fn_name):
        try:
            self.app.root.after(0, getattr(self.app, fn_name))
        except Exception:
            pass

    def _popup(self, hwnd):
        try:
            import ctypes
            from ctypes import wintypes as wt
            user32 = ctypes.windll.user32
            menu = user32.CreatePopupMenu()
            user32.AppendMenuW(menu, self.MF_STRING, 1, "فتح Mini IDM")
            user32.AppendMenuW(menu, self.MF_STRING, 2, "خروج نهائي")
            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            cmd = user32.TrackPopupMenu(menu, self.TPM_RIGHTBUTTON | self.TPM_RETURNCMD,
                                        pt.x, pt.y, 0, hwnd, None)
            user32.DestroyMenu(menu)
            if cmd == 1:
                self._call("_bring_to_front")
            elif cmd == 2:
                self._call("_quit_app")
        except Exception:
            pass

    def _run(self):
        try:
            import ctypes
            from ctypes import wintypes as wt
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            kernel32 = ctypes.windll.kernel32
            WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT,
                                         wt.WPARAM, wt.LPARAM)

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                            ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                            ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                            ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                            ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]

            class NOTIFYICONDATAW(ctypes.Structure):
                _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT),
                            ("uFlags", wt.UINT), ("uCallbackMessage", wt.UINT),
                            ("hIcon", wt.HICON), ("szTip", wt.WCHAR * 128),
                            ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD),
                            ("szInfo", wt.WCHAR * 256), ("uVersion", wt.UINT),
                            ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD)]

            tray = self

            def wndproc(hwnd, msg, wparam, lparam):
                if msg == tray.TRAY_MSG:
                    if lparam in (tray.WM_LBUTTONUP, tray.WM_LBUTTONDBLCLK):
                        tray._call("_bring_to_front")
                    elif lparam == tray.WM_RBUTTONUP:
                        tray._popup(hwnd)
                    return 0
                if msg == 0x0010:      # WM_CLOSE
                    user32.DestroyWindow(hwnd)
                    return 0
                if msg == 0x0002:      # WM_DESTROY
                    user32.PostQuitMessage(0)
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            proc = WNDPROC(wndproc)
            self._keep.append(proc)
            hinst = kernel32.GetModuleHandleW(None)
            cls_name = "MiniIDMTrayWnd"
            wc = WNDCLASSW()
            wc.lpfnWndProc = proc
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassW(ctypes.byref(wc))
            hwnd = user32.CreateWindowExW(0, cls_name, "Mini IDM", 0, 0, 0, 0, 0,
                                          None, None, hinst, None)
            if not hwnd:
                return
            self.hwnd = hwnd
            hicon = None
            try:
                if self.icon_path and os.path.isfile(self.icon_path):
                    hicon = user32.LoadImageW(None, self.icon_path, self.IMAGE_ICON, 0, 0,
                                              self.LR_LOADFROMFILE | self.LR_DEFAULTSIZE)
            except Exception:
                hicon = None
            if not hicon:
                hicon = user32.LoadIconW(
                    None, ctypes.cast(ctypes.c_void_p(self.IDI_APPLICATION), wt.LPCWSTR))
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = 1
            nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
            nid.uCallbackMessage = self.TRAY_MSG
            nid.hIcon = hicon
            nid.szTip = self.tooltip[:127]
            self._nid = nid
            if not shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(nid)):
                return
            self._ready = True
            msg = wt.MSG()
            while not self._stop and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            self._ready = False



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
    # مجلد المستخدم — لما البرنامج متثبت في Program Files ومش قابل للكتابة
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cand = os.path.join(local, "MiniIDM", exe_name)
        if os.path.isfile(cand):
            return cand
    # جوه حزمة PyInstaller
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = os.path.join(meipass, exe_name)
        if os.path.isfile(cand):
            return cand
    return None


_COOKIE_BROWSERS = ("chrome", "edge", "firefox", "brave", "opera")


_BROWSER_PROFILE_DIRS = {
    "chrome": ("LOCALAPPDATA", "Google", "Chrome", "User Data"),
    "edge": ("LOCALAPPDATA", "Microsoft", "Edge", "User Data"),
    "brave": ("LOCALAPPDATA", "BraveSoftware", "Brave-Browser", "User Data"),
    "opera": ("APPDATA", "Opera Software", "Opera Stable"),
    "firefox": ("APPDATA", "Mozilla", "Firefox", "Profiles"),
}


def _browser_available(name):
    """هل المتصفح ده متثبت على الجهاز؟ بنتأكد قبل ما نجرّب نقرأ كوكيزه
    عشان ما نضيّعش وقت في محاولات فاشلة."""
    if os.name != "nt":
        return True
    parts = _BROWSER_PROFILE_DIRS.get(name)
    if not parts:
        return True
    base = os.environ.get(parts[0]) or ""
    if not base:
        return False
    return os.path.isdir(os.path.join(base, *parts[1:]))


def _cookie_candidates(preferred=None):
    """المتصفح اللي نجح قبل كده الأول، وبعده المتصفحات المتثبتة، وفي الآخر من غير كوكيز."""
    names = [b for b in _COOKIE_BROWSERS if _browser_available(b)]
    if preferred and preferred in names:
        names.remove(preferred)
        names.insert(0, preferred)
    return [(b,) for b in names] + [None]


def _this_user():
    """اسم مستخدم ويندوز الحالي — بنستخدمه عشان نميّز نسخة كل مستخدم على الجهاز."""
    for key in ("USERNAME", "USER", "LOGNAME"):
        v = (os.environ.get(key) or "").strip()
        if v:
            return v
    return ""


def _is_bot_check(text):
    t = (text or "").lower()
    return ("bot" in t) or ("sign in" in t) or ("cookies" in t)


class _Paused(Exception):
    """يتقال لما المستخدم يوقف التحميل مؤقتاً — مش خطأ، والملفات الجزئية بتفضل
    عشان الاستئناف يكمّل من مكان ما وقف."""


class _Aborted(Exception):
    """اتصال من الاتصالات وقع، فبنوقف الباقي — الخطأ الأصلي هو اللي بيتقال للمستخدم."""


class _ConnRefused(Exception):
    """السيرفر رفض اتصال زيادة (429/503) — الاتصال ده بيسيب شغله وبيخرج،
    والباقي بيكمّل. مش خطأ يستاهل نفشّل التحميل كله."""


# ================= عدد الاتصالات المتكيّف (3.11) =================
# بنبدأ من عدد الأجزاء اللي اختاره المستخدم، وبعدين بنقيس السرعة الكلية كل نافذة
# قصيرة ونزوّد اتصال واحد كل مرة طالما السرعة بتزيد فعلًا. أول ما الزيادة تبطّل
# تفرق بنثبّت على أفضل عدد شفناه ونرجّع الاتصالات الزيادة.
ADAPTIVE_MAX_CONNECTIONS = 16          # سقف الاتصالات اللي التكييف ممكن يوصلها
ADAPTIVE_MIN_SIZE = 8 * 1024 * 1024    # أقل حجم يستاهل القياس (الأصغر بيخلص قبل ما نقيس)
ADAPTIVE_WARMUP_SECONDS = 1.5          # بنستنى السرعة تستقر قبل أول قرار
ADAPTIVE_WINDOW_SECONDS = 1.5          # طول نافذة القياس
ADAPTIVE_GAIN_RATIO = 0.15             # لازم تحسّن ١٥٪ على الأقل عشان نعتبر الزيادة مفيدة
ADAPTIVE_STALL_WINDOWS = 2             # نافذتين من غير تحسّن = الزيادة مش بتفيد


def _adaptive_new_state(start, cap=ADAPTIVE_MAX_CONNECTIONS):
    """حالة قرار عدد الاتصالات لتحميل واحد — بتتبني مرة واحدة في أول التحميل."""
    try:
        cap = max(1, int(cap or ADAPTIVE_MAX_CONNECTIONS))
        start = min(max(1, int(start or 1)), cap)
    except (TypeError, ValueError):
        start, cap = 1, ADAPTIVE_MAX_CONNECTIONS
    return {
        "start": start,
        "conns": start,          # العدد الحالي
        "cap": cap,
        "best_conns": start,     # العدد اللي جاب أحسن سرعة بفرق يستاهل
        "best_speed": 0.0,       # السرعة عند best_conns
        "max_speed": 0.0,        # أعلى سرعة شفناها خالص
        "last_speed": 0.0,       # سرعة آخر نافذة
        "last_conns": start,     # عدد الاتصالات في آخر نافذة
        "stall": 0,              # نوافذ ورا بعض من غير تحسّن
        "probes": 0,             # مرات الزيادة اللي جرّبناها
        "settled": False,
        "stop_reason": "",       # "cap" أو "no-gain"
        "pushback": False,       # السيرفر رفض اتصالات زيادة (429/503)
    }


def _adaptive_conns_step(state, conns, speed):
    """قرار عدد الاتصالات بعد نافذة قياس.

    بيرجّع (action, new_conns)، و action واحدة من:
      "hold"   — استنى نافذة تانية من غير تغيير
      "grow"   — زوّد اتصال واحد
      "settle" — ثبّت على العدد اللي في new_conns (أفضل عدد شفناه)
    """
    try:
        conns = max(1, int(conns))
        speed = max(0.0, float(speed or 0))
    except (TypeError, ValueError):
        return "hold", 1
    state["conns"] = conns
    if state.get("settled"):
        return "settled", state["best_conns"]
    if speed > (state.get("max_speed") or 0.0):
        state["max_speed"] = speed
    best = state.get("best_speed") or 0.0
    # بنغيّر العدد الأمثل بس لو الفرق يستاهل — فرق بسيط مش دليل على حاجة
    if best <= 0 or speed >= best * (1 + ADAPTIVE_GAIN_RATIO):
        state["best_speed"] = speed
        state["best_conns"] = conns
    last_speed = state.get("last_speed") or 0.0
    last_conns = state.get("last_conns") or conns
    state["last_speed"] = speed
    state["last_conns"] = conns
    if speed <= 0 or last_speed <= 0:
        # أول نافذة (أو نافذة من غير بيانات) = خط الأساس بس، مفيش قرار
        return "hold", conns
    gain = speed / last_speed - 1.0
    if gain >= ADAPTIVE_GAIN_RATIO:
        state["stall"] = 0
        if conns >= state["cap"]:
            # السرعة لسه بتزيد بس وصلنا السقف بتاعنا
            state["stop_reason"] = "cap"
            state["settled"] = True
            return "settle", conns
        state["probes"] = state.get("probes", 0) + 1
        return "grow", conns + 1
    # مفيش تحسّن واضح
    if conns > last_conns:
        # أول نافذة بعد ما زوّدنا — بنأكد بنافذة تانية قبل ما نحكم
        state["stall"] = 1
        return "hold", conns
    state["stall"] = state.get("stall", 0) + 1
    if state["stall"] >= ADAPTIVE_STALL_WINDOWS:
        state["stop_reason"] = "no-gain"
        state["settled"] = True
        return "settle", state["best_conns"]
    if not state.get("probes"):
        # لسه ما جرّبناش نزوّد ولا مرة — بنجرّب مرة قبل ما نحكم
        state["probes"] = 1
        return "grow", conns + 1
    return "hold", conns


class DownloadManagerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("مدير التحميلات - Mini IDM 3.11.4")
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
        self._last_fetch_error = ""
        self._preferred_browser = None   # آخر متصفح نجح في قراءة كوكيزه
        self._parts_value = 8            # عدد أجزاء/اتصالات التحميل المتوازي
        self._pending_fetch_url = None
        self._speed_limit = 0
        self._url_headers = {}   # آخر رابط اتطلب جلب جوداته

        # طابور التحميلات: قائمة مهام + عامل خلفي بينزّلها واحدة ورا التانية
        self.jobs = []
        self._job_counter = 0
        self._active_job = None
        self._queue_lock = threading.Lock()
        self._ui_refresh_pending = False
        threading.Thread(target=self._queue_worker, daemon=True).start()

        # مستمع محلي لإضافة المتصفح: بيستقبل روابط من الإضافة على نفس الجهاز بس
        self._extension_listener_on = False
        self._server = None
        # كود ربط الإضافة: بيتولد مرة واحدة بس ويفضل ثابت على الجهاز، فالمستخدم
        # بيكتبه في الإضافة مرة واحدة وخلاص. لو الملف اتمسح بيتولد كود جديد.
        try:
            import secrets
            self.api_token = self._load_api_token() or secrets.token_hex(4).upper()
            self._save_api_token(self.api_token)
        except Exception:
            self.api_token = "MINIIDM1"
        threading.Thread(target=self._start_extension_listener, daemon=True).start()

        self._build_ui()
        # استرجاع حالة النافذة والقايمة من آخر مرة (الحجم، التكبير، إخفاء القايمة)
        self._apply_saved_state()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        # مراقبة الحافظة: أول ما تنسخ رابط تحميل يتحط في الخانة لوحده
        self._clip_last = ""
        self._clip_on = True
        try:
            self.root.after(2500, self._watch_clipboard)
        except Exception:
            pass
        # ترتيب التحميلات في مجلدات + أيقونة جنب الساعة
        self._sort_on = True
        self._tray = None
        self._init_tray()

    def _build_ui(self):
        # قائمة بسيطة: تصغير للنافذة (يفضل شغال) أو خروج نهائي
        menubar = tk.Menu(self.root)
        filemenu = tk.Menu(menubar, tearoff=0)
        filemenu.add_command(label="تنزيل ffmpeg (للدمج)", command=lambda: self._install_ffmpeg_async(True))
        filemenu.add_command(label="كود ربط الإضافة", command=self.show_api_token)
        filemenu.add_command(label="فتح مجلد إضافة المتصفح (كروم/إيدج)", command=self.open_extension_folder)
        filemenu.add_command(label="تصغير (يفضل شغال في الخلفية)", command=self.root.iconify)
        speedmenu = tk.Menu(filemenu, tearoff=0)
        self._speed_var = tk.StringVar(value=str(self._speed_limit // 1048576) if self._speed_limit else "0")
        for _label, _val in (("بلا حد", "0"), ("1 ميجا/ث", "1"),
                             ("2 ميجا/ث", "2"), ("5 ميجا/ث", "5"),
                             ("10 ميجا/ث", "10")):
            speedmenu.add_radiobutton(label=_label, value=_val,
                                      variable=self._speed_var,
                                      command=self._on_speed_limit_changed)
        filemenu.add_cascade(label="حد السرعة", menu=speedmenu)
        self._sort_var = tk.BooleanVar(value=True)
        filemenu.add_checkbutton(label="ترتيب التحميلات في مجلدات (فيديو/مضغوط/...)",
                                 variable=self._sort_var, command=self._on_sort_toggle)
        self._clip_var = tk.BooleanVar(value=True)
        filemenu.add_checkbutton(label="مراقبة الحافظة (تلتقط الرابط لوحدها)",
                                 variable=self._clip_var, command=self._on_clip_toggle)
        filemenu.add_separator()
        filemenu.add_command(label="خروج نهائي", command=self._quit_app)
        menubar.add_cascade(label="الملف", menu=filemenu)
        try:
            self.root.config(menu=menubar)
        except Exception:
            pass
        # إطار الرابط
        url_frame = ttk.LabelFrame(self.root, text="رابط التحميل (فيديو أو ملف مباشر)", padding=10)
        url_frame.pack(fill="x", padx=15, pady=10)

        self.url_entry = ttk.Entry(url_frame, width=55)
        self.url_entry.pack(side="left", padx=(0, 10), expand=True, fill="x")
        # Ctrl+V ممكن ما يشتغلش لما الكيبورد يكون عربي، فبنربطه يدوياً
        self.url_entry.bind("<Control-v>", self._on_paste_key)
        self.url_entry.bind("<Control-V>", self._on_paste_key)
        self.url_entry.bind("<KeyRelease>", self._on_url_changed)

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

        # عدد الأجزاء المتوازية — أكثر = أسرع مع السيرفرات اللي بتحدد سرعة الاتصال
        ttk.Label(quality_frame, text="عدد الأجزاء:").pack(side="left", padx=(15, 5))
        self.parts_combo = ttk.Combobox(quality_frame, state="readonly", width=5,
                                        values=("4", "8", "16", "32"))
        self.parts_combo.set("8")
        self.parts_combo.pack(side="left")
        self.parts_combo.bind("<<ComboboxSelected>>", self._on_parts_changed)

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

        # زر "عن البرنامج" + سطر المطوّر — زي بطاقة About في تطبيق العربية
        ttk.Button(self.root, text="ℹ️ عن البرنامج", command=self.show_about).pack(pady=(0, 2))
        ttk.Label(self.root, text="المطوّر: أيمن خليل — aymankhalel@hotmail.com").pack(pady=(0, 10))

    def show_about(self):
        """نافذة تعريف بالبرنامج والمطوّر."""
        if self._extension_listener_on:
            ext = "إضافة المتصفح: شغالة ✅ (افتح أي فيديو ودوس زرار التحميل)"
        else:
            ext = "إضافة المتصفح: مش شغالة (المنفذ مشغول)"
        messagebox.showinfo(
            "عن البرنامج",
            "Mini IDM — مدير التحميلات\n"
            "الإصدار 1.0\n\n"
            "المطوّر: أيمن خليل\n"
            "البريد الإلكتروني:\n"
            "aymankhalel@hotmail.com\n"
            "aymankhalel1@gmail.com\n\n"
            + ext,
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

    def _init_tray(self):
        """أيقونة البرنامج جنب الساعة — لو فشلت لأي سبب البرنامج بيفضل شغال عادي."""
        try:
            if os.name != "nt":
                return
            icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")
            tray = _TrayIcon(self, icon, "Mini IDM")
            self._tray = tray if tray.start() else None
        except Exception:
            self._tray = None

    def _hide_to_tray(self):
        """يخفي النافذة من شريط المهام ويخلي الأيقونة جنب الساعة (أو يصغّر لو مفيش أيقونة)."""
        try:
            if self._tray is not None:
                self.root.withdraw()
            else:
                self.root.iconify()
        except Exception:
            pass

    def _on_sort_toggle(self):
        try:
            self._sort_on = bool(self._sort_var.get())
        except Exception:
            pass
        self.update_status("ترتيب المجلدات: " + ("شغال" if self._sort_on else "مقفول"), 0)

    def _move_to_category(self, filepath):
        """ينقل الملف الخالص لمجلد التصنيف تحت مسار الحفظ. بيرجّع المسار الجديد أو None."""
        if not getattr(self, "_sort_on", True):
            return None
        name = os.path.basename(filepath)
        target_dir = os.path.join(self.save_path, _category_for(name))
        if os.path.abspath(os.path.dirname(filepath)) == os.path.abspath(target_dir):
            return None
        os.makedirs(target_dir, exist_ok=True)
        target = os.path.join(target_dir, name)
        if os.path.exists(target):
            stem, ext = os.path.splitext(name)
            i = 1
            while os.path.exists(target):
                target = os.path.join(target_dir, f"{stem} ({i}){ext}")
                i += 1
        shutil.move(filepath, target)
        return target

    def _on_clip_toggle(self):
        try:
            self._clip_on = bool(self._clip_var.get())
        except Exception:
            pass
        self.update_status("مراقبة الحافظة: " + ("شغالة" if self._clip_on else "مقفولة"), 0)

    def _watch_clipboard(self):
        """زي IDM: يبص على الحافظة كل شوية، وأول ما يلاقي رابط تحميل يحطه في الخانة."""
        try:
            if self._clip_on:
                txt = ""
                try:
                    txt = self.root.clipboard_get()
                except Exception:
                    txt = ""
                txt = (txt or "").strip()
                if txt and txt != self._clip_last:
                    self._clip_last = txt
                    if len(txt) < 2000 and _looks_downloadable(txt):
                        self._on_clipboard_url(txt)
        except Exception:
            pass
        finally:
            try:
                self.root.after(1200, self._watch_clipboard)
            except Exception:
                pass

    def _on_clipboard_url(self, url):
        """رابط جديد في الحافظة: نجيبه في الخانة ونطلّع النافذة — من غير أي رسائل مزعجة."""
        try:
            if self.root.state() == "iconic":
                self.root.deiconify()
            self.root.lift()
        except Exception:
            pass
        try:
            self.url_entry.delete(0, "end")
            self.url_entry.insert(0, url)
            self.update_status("رابط جديد في الحافظة — دوس «جلب الجودات»", 0)
        except Exception:
            pass

    def show_api_token(self):
        """يعرض كود الربط اللي الإضافة بتطلبه أول مرة."""
        try:
            messagebox.showinfo(
                "Mini IDM",
                "كود ربط الإضافة:\n\n%s\n\nاكتبه مرة واحدة في إضافة المتصفح، "
                "وهيفضل شغال معاك بعد كده حتى لو قفلت البرنامج وفتحته."
                % self.api_token)
        except Exception:
            pass

    def open_extension_folder(self):
        """يفتح مجلد إضافة المتصفح المرفقة مع البرنامج."""
        ext_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "extension")
        if not os.path.isdir(ext_dir):
            messagebox.showwarning("تنبيه", f"مجلد الإضافة غير موجود:\n{ext_dir}")
            return
        try:
            if os.name == "nt":
                os.startfile(ext_dir)
            else:
                subprocess.Popen(["xdg-open", ext_dir])
        except Exception as e:
            messagebox.showwarning("تنبيه", f"مش قادر أفتح المجلد:\n{ext_dir}\n{e}")

    def open_save_folder(self):
        """يفتح مجلد التحميل في مستكشف الملفات — زي IDM."""
        folder = self.save_path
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

    def _normalize_video_url(self, url):
        """يخلي الرابط فيديو واحد بس — يشيل قوائم التشغيل وبارامترات يوتيوب الزيادة."""
        try:
            u = urllib.parse.urlparse((url or "").strip())
            host = (u.netloc or "").lower()
            if "youtube.com" in host or "youtu.be" in host:
                vid = None
                path = u.path or ""
                if "youtu.be" in host:
                    vid = path.strip("/").split("/")[0]
                elif path.startswith(("/shorts/", "/live/", "/embed/", "/v/")):
                    parts = path.strip("/").split("/")
                    if len(parts) > 1:
                        vid = parts[1]
                else:
                    vid = urllib.parse.parse_qs(u.query).get("v", [""])[0]
                if vid:
                    return "https://www.youtube.com/watch?v=" + vid.split("&")[0]
        except Exception:
            pass
        return url

    def is_youtube_url(self, url):
        return "youtube.com" in url or "youtu.be" in url

    # امتدادات الملفات المباشرة — الروابط دي تنزل بالتحميل المتعدد مش بأداة الفيديو
    DIRECT_EXTS = (".mp4", ".mp3", ".mkv", ".webm", ".avi", ".mov", ".zip", ".rar", ".7z",
                   ".exe", ".msi", ".apk", ".pdf", ".doc", ".docx", ".xls", ".xlsx",
                   ".ppt", ".pptx", ".jpg", ".jpeg", ".png", ".gif", ".iso", ".tar", ".gz")

    ARCHIVE_HINTS = ("/zip/refs/", "/archive/refs/", "codeload.github.com",
                     "/releases/download/", "?download=1", "/download/", "/get/")

    def _looks_like_direct_file(self, url):
        low = url.lower()
        path = low.split("?")[0].split("#")[0]
        if path.endswith(self.DIRECT_EXTS):
            return True
        # روابط تحميل ملفات مش بتنتهي بامتداد (زي codeload.github.com/.../zip/refs/heads/main)
        if any(h in low for h in self.ARCHIVE_HINTS):
            return not self.is_youtube_url(url)
        return False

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
        """يختار طريقة التحميل لوحده: فيديو (أي موقع مدعوم) أو ملف مباشر."""
        url = self._normalize_video_url(job["url"])
        job["url"] = url
        if self.is_youtube_url(url) and "watch?v=" not in url:
            raise RuntimeError(
                "ده لينك قناة أو قائمة تشغيل، مش فيديو.\n"
                "افتح الفيديو اللي عايزه وانسخ رابطه من شريط العنوان، "
                "والبرنامج هينزّل الفيديو ده لوحده.")
        if self._looks_like_direct_file(url):
            self._download_direct_file(job)
        elif self.is_youtube_url(url) or self._probe_media(url):
            self._download_media(job)
        else:
            self._download_direct_file(job)

    # ================= إضافة المتصفح =================
    EXTENSION_PORT = 8765   # منفذ محلي بس (127.0.0.1) — الإضافة بتكلم البرنامج منه
    # اسم مستخدم ويندوز بتاع النسخة دي — عشان كل مستخدم على نفس الجهاز يعرف نسخته
    _instance_user = _this_user()

    def _session_is_active(self):
        """هل جلسة ويندوز دي هي الظاهرة على الشاشة دلوقتي؟
        لو مستخدم تاني عمل switch، الجلسة بتتحول لـ disconnected ونرجّع False."""
        if os.name != "nt":
            return True
        try:
            import ctypes
            from ctypes import wintypes
            size = wintypes.DWORD(0)
            buf = ctypes.c_void_p()
            ok = ctypes.windll.wtsapi32.WTSQuerySessionInformationW(
                None, 0xFFFFFFFF, 8, ctypes.byref(buf), ctypes.byref(size))  # 8 = WTSConnectState
            if not ok:
                return True
            try:
                val = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD)).contents.value
            finally:
                ctypes.windll.wtsapi32.WTSFreeMemory(buf)
            return val == 0  # WTSActive
        except Exception:
            return True

    def _api_auth_ok(self, handler):
        """كل طلب من الإضافة لازم يجيب كود الربط، والـ Origin يكون إضافة متصفح
        (أو غايب لو الطلب جاي من أداة محلية). أي حاجة تانية تترفض."""
        try:
            origin = (handler.headers.get("Origin") or "").strip()
            if origin and not (origin.startswith("chrome-extension://")
                               or origin.startswith("moz-extension://")):
                return False
            q = urllib.parse.parse_qs(urllib.parse.urlparse(handler.path).query)
            token = (handler.headers.get("X-MiniIDM-Token")
                     or (q.get("token") or [""])[0] or "").strip()
            return bool(token) and token.upper() == str(self.api_token).upper()
        except Exception:
            return False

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

            def do_OPTIONS(self):
                # طلب تحقق CORS: أي صفحة ويب بتبعت طلب للبرنامج بهيدر كود الربط
                # المتصفح بيسأل الأول بهذا الطلب. لو مردّناش عليه الطلب كله بيفشل،
                # فالرد هنا ضروري حتى لو الطلبات بتيجي من الـ background أصلًا.
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "X-MiniIDM-Token, Content-Type")
                self.send_header("Access-Control-Max-Age", "600")
                self.end_headers()

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/ping":
                    self._send_json({"ok": True, "app": "Mini IDM",
                                     "user": app._instance_user})
                    return
                if parsed.path == "/check":
                    if not app._api_auth_ok(self):
                        self._send_json({"ok": False, "need_token": True}, 401)
                        return
                    self._send_json({"ok": True, "app": "Mini IDM"})
                    return
                if parsed.path in ("/add", "/open") and not app._api_auth_ok(self):
                    self._send_json({"ok": False, "need_token": True,
                                     "message": "unauthorized"}, 401)
                    return
                if parsed.path == "/add":
                    q = urllib.parse.parse_qs(parsed.query)
                    url = (q.get("url") or [""])[0].strip()
                    ok, msg = app._extension_add_url(
                        url, (q.get("referer") or [""])[0],
                        (q.get("ua") or [""])[0])
                    self._send_json({"ok": ok, "message": msg})
                    return
                if parsed.path == "/show":
                    # نسخة تانية من البرنامج بتحاول تفتح: نجيب النافذة لقدام ونفضل شغالين
                    app._show_window()
                    self._send_json({"ok": True, "app": "Mini IDM"})
                    return
                if parsed.path == "/open":
                    # زرار الفيديو في المتصفح: الرابط بس يروح للبرنامج،
                    # ونافذته تتجاب لقدام عشان المستخدم يختار الجودة ويدوس بدء التحميل
                    q = urllib.parse.parse_qs(parsed.query)
                    url = (q.get("url") or [""])[0].strip()
                    ok, msg = app._extension_open_url(
                        url, (q.get("referer") or [""])[0],
                        (q.get("ua") or [""])[0])
                    self._send_json({"ok": ok, "message": msg})
                    return
                self._send_json({"ok": False, "message": "مسار غير معروف"}, 404)

        # حلقة إدارة: كل مستخدم ويندوز عنده نسخته، بس المنفذ واحد على الجهاز.
        # فالجلسة اللي مش ظاهرة (مستخدم تاني عامل switch) بتسيب المنفذ،
        # واللي ظاهرة بتاخده. التحميلات الشغالة مش بتتأثر.
        while True:
            active = self._session_is_active()
            if active and self._server is None:
                try:
                    srv = http.server.ThreadingHTTPServer(
                        ("127.0.0.1", self.EXTENSION_PORT), _ExtensionHandler)
                except OSError:
                    srv = None
                if srv is not None:
                    self._server = srv
                    self._extension_listener_on = True
                    threading.Thread(target=srv.serve_forever, daemon=True).start()
            elif (not active) and self._server is not None:
                srv, self._server = self._server, None
                self._extension_listener_on = False
                try:
                    srv.shutdown()
                    srv.server_close()
                except Exception:
                    pass
            time.sleep(3)

    def _remember_headers(self, url, referer=None, ua=None):
        h = {}
        if referer:
            h["Referer"] = referer
        if ua:
            h["User-Agent"] = ua
        if h:
            self._url_headers[url] = h
        return h

    def _extension_add_url(self, url, referer=None, ua=None):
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
        hdrs = self._remember_headers(url, referer, ua)
        if self._looks_like_direct_file(url):
            self._new_job(url, headers=hdrs)
            self.update_status("وصل رابط من المتصفح 🌐")
            return True, "تمت الإضافة إلى الطابور ✅"
        # فيديو: الرابط بس يروح للبرنامج، ونافذته تتجاب لقدام
        return self._extension_open_url(url)

    def _extension_open_url(self, url, referer=None, ua=None):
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
        self._remember_headers(url, referer, ua)
        self.root.after(0, lambda: self._open_url_in_app(url))
        return True, "تم إرسال الرابط إلى البرنامج — اختر الجودة ودوس بدء التحميل"

    def _open_url_in_app(self, url):
        """(في خيط الواجهة) يحط الرابط في الخانة، يجيب النافذة لقدام،
        ويجلب الجودات أوتوماتيك لو الرابط فيديو (الملف المباشر ملهوش جودة)."""
        self.url_entry.delete(0, tk.END)
        self.url_entry.insert(0, url)
        self._bring_to_front()
        if self._looks_like_direct_file(url):
            self.update_status("وصل رابط من المتصفح — دوس بدء التحميل", 0)
            return
        self.update_status("جاري جلب الجودات المتاحة...", 0)
        self.fetch_btn.config(state="disabled")
        self._pending_fetch_url = url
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

    def _new_job(self, url, quality_label=None, format_code=None, headers=None):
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
            "headers": headers or self._url_headers.get(url) or {},
        }
        with self._queue_lock:
            self.jobs.append(job)
        self._refresh_queue_ui()
        return job

    def _next_waiting_job(self):
        with self._queue_lock:
            for job in self.jobs:
                if not job["removed"] and job["status"] == "waiting":
                    return job
        return None

    def _queue_worker(self):
        """عامل خلفي: ياخد أول مهمة منتظرة وينزّلها، واحدة ورا التانية."""
        while True:
            job = self._next_waiting_job()
            if job is None:
                time.sleep(0.5)
                continue
            self._run_job(job)

    def _run_job(self, job):
        self._active_job = job
        job["attempts"] += 1
        job["status"] = "downloading"
        job["status_text"] = "جاري التحميل..."
        job["pause_event"].clear()
        self._refresh_queue_ui()
        # تحديد المهمة الشغالة في القايمة عشان أزرار الإيقاف/المتابعة تشتغل عليها على طول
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
                time.sleep(self.RETRY_DELAY)
                if not job["removed"]:
                    job["status"] = "waiting"
            else:
                job["status"] = "failed"
                job["status_text"] = f"فشل ❌: {str(e)[:60]}"
                self.update_status("فشل التحميل", job["progress"])
        finally:
            if self._active_job is job:
                self._active_job = None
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
    FFMPEG_URLS = (
        "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
        "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip",
    )

    def _ffmpeg_target_dir(self):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        d = os.path.join(base, "MiniIDM")
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
        return d

    def _bundled_ffmpeg_zip(self):
        """مسار ffmpeg.zip المضمّن مع التثبيت، لو موجود (مفيش تحميل ولا إنترنت)."""
        base = os.path.dirname(os.path.abspath(__file__))
        for name in ("ffmpeg.xz", "ffmpeg.zip"):
            for cand in (os.path.join(base, name), os.path.join(base, "..", name)):
                cand = os.path.abspath(cand)
                if os.path.isfile(cand):
                    return cand
        return None

    def _extract_bundled_ffmpeg(self, zip_path):
        """يفك ffmpeg.exe المضمّن في مجلد المستخدم — مرة واحدة، بدون إنترنت."""
        import zipfile
        try:
            dest = os.path.join(self._ffmpeg_target_dir(), "ffmpeg.exe")
            self.update_status("جاري تجهيز ffmpeg...", 50)
            tmp = dest + ".tmp"
            if str(zip_path).lower().endswith(".xz"):
                import lzma
                with lzma.open(zip_path, "rb") as src, open(tmp, "wb") as out:
                    shutil.copyfileobj(src, out)
            else:
                with zipfile.ZipFile(zip_path) as z:
                    member = None
                    for name in z.namelist():
                        if name.lower().endswith("ffmpeg.exe"):
                            member = name
                            break
                    if member is None:
                        raise RuntimeError("ffmpeg.exe مش موجود في الملف المضمّن")
                    with z.open(member) as src, open(tmp, "wb") as out:
                        shutil.copyfileobj(src, out)
            os.replace(tmp, dest)
            self.update_status("ffmpeg جاهز — الدمج شغال", 100)
        except Exception as e:
            self._log_error("bundled ffmpeg extract failed: " + str(e))
            threading.Thread(target=self._install_ffmpeg_worker, daemon=True).start()

    def _install_ffmpeg_async(self, ask=True, startup=False):
        """ينزّل ffmpeg مرة واحدة ويحطه في مجلد المستخدم — من غير أي خطوات يدوية.
        عند تشغيل البرنامج (startup) بيسكت خالص لو ffmpeg موجود."""
        if _find_ffmpeg():
            if startup or not ask:
                return
            messagebox.showinfo("Mini IDM", "ffmpeg موجود بالفعل والدمج شغال.")
            return
        bundled = self._bundled_ffmpeg_zip()
        if bundled:
            threading.Thread(target=self._extract_bundled_ffmpeg,
                             args=(bundled,), daemon=True).start()
            return
        if ask:
            ok = messagebox.askyesno(
                "Mini IDM",
                "الدمج (صوت + صورة بأعلى جودة) محتاج أداة مساعدة اسمها ffmpeg.\n"
                "أنزّلها دلوقتي؟ حجمها حوالي 120 ميجا، مرة واحدة بس.")
            if not ok:
                return
        threading.Thread(target=self._install_ffmpeg_worker, daemon=True).start()

    def _install_ffmpeg_worker(self):
        import zipfile
        target_dir = self._ffmpeg_target_dir()
        dest = os.path.join(target_dir, "ffmpeg.exe")
        tmp_zip = os.path.join(target_dir, "ffmpeg-download.zip")
        last_err = None
        for url in self.FFMPEG_URLS:
            try:
                self.update_status("جاري تنزيل ffmpeg... 0%", 0)
                with requests.get(url, stream=True, timeout=30) as r:
                    r.raise_for_status()
                    total = int(r.headers.get("content-length") or 0)
                    done = 0
                    with open(tmp_zip, "wb") as f:
                        for chunk in r.iter_content(chunk_size=262144):
                            if not chunk:
                                continue
                            f.write(chunk)
                            done += len(chunk)
                            if total:
                                pct = done * 100 // total
                                self.update_status(f"جاري تنزيل ffmpeg... {pct}%", pct)
                self.update_status("جاري فك الضغط...", 95)
                with zipfile.ZipFile(tmp_zip) as z:
                    member = None
                    for name in z.namelist():
                        if name.lower().endswith("/bin/ffmpeg.exe"):
                            member = name
                            break
                    if member is None:
                        raise RuntimeError("ffmpeg.exe مش موجود في الملف اللي نزل")
                    with z.open(member) as src, open(dest, "wb") as out:
                        shutil.copyfileobj(src, out)
                try:
                    os.remove(tmp_zip)
                except Exception:
                    pass
                self.update_status("ffmpeg اتنزّل — الدمج شغال دلوقتي ✅", 100)
                self.root.after(0, lambda: messagebox.showinfo(
                    "Mini IDM", "ffmpeg اتنزّل تمام. جرّب التحميل تاني."))
                return
            except Exception as e:
                last_err = e
                continue
        self._log_error("ffmpeg download failed: " + str(last_err))
        self.update_status("فشل تنزيل ffmpeg", 0)
        self.root.after(0, lambda: messagebox.showerror(
            "خطأ", "تعذر تنزيل ffmpeg.\nاتأكد من الإنترنت وجرّب تاني من قائمة الملف > تنزيل ffmpeg."))

    def _log_error(self, text):
        """يحفظ آخر خطأ في ملف في البيت، عشان يتبعت بسهولة لو حصلت مشكلة."""
        try:
            path = os.path.join(os.path.expanduser("~"), ".miniidm_error.log")
            with open(path, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + text + "\n")
        except Exception:
            pass

    def _token_path(self):
        return os.path.join(os.path.expanduser("~"), ".miniidm_api_token")

    def _load_api_token(self):
        """كود الربط المحفوظ من أول تشغيل — عشان ما يتغيرش كل مرة."""
        try:
            with open(self._token_path(), "r", encoding="utf-8") as f:
                tok = f.read().strip().upper()
            return tok if len(tok) >= 6 else ""
        except Exception:
            return ""

    def _save_api_token(self, tok):
        try:
            with open(self._token_path(), "w", encoding="utf-8") as f:
                f.write(tok)
        except Exception:
            pass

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
                "preferred_browser": self._preferred_browser,
                "parts": self._parts_value,
                "speed_limit": self._speed_limit,
            }
            with open(self._state_path(), "w", encoding="utf-8") as f:
                json.dump(state, f)
        except Exception:
            pass

    def _apply_saved_state(self):
        saved = self._load_window_state()
        if not saved:
            return
        if saved.get("preferred_browser"):
            self._preferred_browser = saved["preferred_browser"]
        try:
            lim = int(saved.get("speed_limit") or 0)
            if lim in (0, 1048576, 2097152, 5242880, 10485760):
                self._speed_limit = lim
                self._speed_var.set(str(lim // 1048576) if lim else "0")
        except Exception:
            pass
        if saved.get("parts") in self.PARTS_CHOICES:
            self._parts_value = saved["parts"]
            try:
                self.parts_combo.set(str(self._parts_value))
            except Exception:
                pass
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

    PARTS_CHOICES = (4, 8, 16, 32)

    def _parts_count(self):
        """عدد الأجزاء اللي اختاره المستخدم — بيتقرأ من خيوط التحميل،
        فبنرجّع رقم محفوظ بدل ما نقرأ القائمة نفسها."""
        return self._parts_value if self._parts_value in self.PARTS_CHOICES else 8

    def _on_speed_limit_changed(self):
        try:
            mb = int(self._speed_var.get())
        except (TypeError, ValueError):
            mb = 0
        self._speed_limit = mb * 1048576
        self._save_window_state()
        self.update_status("بلا حد للسرعة" if not mb else f"أقصى سرعة: {mb} ميجا/ث", 0)

    def _on_parts_changed(self, event=None):
        try:
            self._parts_value = int(self.parts_combo.get())
        except (TypeError, ValueError):
            self._parts_value = 8
        self._save_window_state()
        self.update_status(f"عدد أجزاء التحميل: {self._parts_value}", 0)

    def _on_url_changed(self, event=None):
        """لما الرابط يتغيّر، الجودات اللي في القايمة مش بتخصه — نصفّرها
        عشان ما تختارش جودة فيديو قديم على رابط جديد بالغلط."""
        try:
            current = self.url_entry.get().strip()
        except Exception:
            return
        if self._qualities_url and current != self._qualities_url:
            self._qualities_url = None
            self.available_qualities.clear()
            try:
                self.quality_combo["values"] = []
                self.quality_combo.set("")
            except Exception:
                pass

    def _on_close(self):
        """زرار X: لو فيه تحميل شغال بيصغّر البرنامج (يفضل في الخلفية مع الإضافة).
        لو مفيش حاجة شغالة بيسأل: تصغير ولا خروج نهائي."""
        self._save_window_state()
        busy = False
        try:
            with self._queue_lock:
                busy = any((not j["removed"]) and j["status"] in
                           ("downloading", "waiting", "paused") for j in self.jobs)
        except Exception:
            busy = False
        if not busy:
            try:
                quit_now = messagebox.askyesno(
                    "إغلاق Mini IDM",
                    "تقفل البرنامج خالص؟\n\nنعم = خروج نهائي\nلا = يفضل شغال جنب الساعة")
            except Exception:
                quit_now = False
            if quit_now:
                self._quit_app()
                return
        self._hide_to_tray()

    def _quit_app(self):
        """خروج نهائي — بيقفل البرنامج والسيرفر المحلي وأيقونة جنب الساعة معاه."""
        self._save_window_state()
        try:
            if self._tray is not None:
                self._tray.stop()
        except Exception:
            pass
        self.root.destroy()

    def _show_window(self):
        """بتتنادى من سيرفر الإضافة أو لما حد يدوس أيقونة البرنامج وهو شغال."""
        try:
            self.root.after(0, self._bring_to_front)
        except Exception:
            pass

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
            self.update_status("جاري إيقاف التحميل...", None)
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
            return f"≈ {size / 1024 / 1024:.0f} ميجا"
        if size >= 1024:
            return f"≈ {size / 1024:.0f} كيلو"
        return f"≈ {size} بايت"

    def _fetch_format_options(self, url):
        """يجلب الجودات المتاحة مع الحجم التقريبي لكل جودة.
        يرجع (عنوان الفيديو، قايمة خيارات) وكل خيار (التسمية، كود الصيغة، نص الحجم)،
        أو (None, None) لو فشل الجلب — وأعلى جودة أول واحدة في القايمة."""
        try:
            ydl_opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
            info = None
            _last = None
            for _browser in _cookie_candidates(self._preferred_browser):
                try:
                    _opts = dict(ydl_opts)
                    if _browser:
                        _opts["cookiesfrombrowser"] = _browser
                    with yt_dlp.YoutubeDL(_opts) as ydl:
                        info = ydl.extract_info(url, download=False)
                    if _browser and _browser[0] != self._preferred_browser:
                        self._preferred_browser = _browser[0]
                        self._save_window_state()
                    break
                except Exception as _e:
                    _last = _e
                    info = None
            if info is None:
                raise _last if _last is not None else RuntimeError("تعذر جلب بيانات الفيديو")
            if isinstance(info, dict) and info.get("_type") == "playlist":
                _entries = [e for e in (info.get("entries") or []) if e]
                if not _entries:
                    return None, None
                info = _entries[0]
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
            if not audio_size:
                _dur = info.get("duration") or 0
                if _dur:
                    for f in formats:
                        if f.get("vcodec") == "none" and f.get("acodec") != "none" and f.get("abr"):
                            audio_size = max(audio_size, f["abr"] * 1000 / 8 * _dur)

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
                if not vsize and vf.get("tbr") and info.get("duration"):
                    # تقدير من معدل البت × المدة لما الحجم مش متاح
                    vsize = vf["tbr"] * 1000 / 8 * info["duration"]
                label = f"فيديو - {h}p"
                # اختيار صيغة فيديو وصوت متوافقة مع مشغل ويندوز وجميع الأجهزة
                code = (f"bestvideo[height<={h}][vcodec^=avc1]+bestaudio[ext=m4a]/"
                        f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
                        f"bestvideo[height<={h}]+bestaudio/best[height<={h}]")
                options.append((label, code, self._format_size(vsize + audio_size)))

            options.append(("صوت فقط (أفضل جودة)", "bestaudio[ext=m4a]/bestaudio/best",
                            self._format_size(audio_size)))
            return info.get("title", ""), options
        except Exception as e:
            self._last_fetch_error = f"{type(e).__name__}: {e}"
            self._log_error("fetch qualities: " + self._last_fetch_error)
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
        # لو وصل رابط تاني أثناء الجلب، النتيجة دي بتاعة رابط قديم — تتجاهل
        if getattr(self, "_pending_fetch_url", None) != url:
            self.root.after(0, lambda: self.fetch_btn.config(state="normal"))
            return
        title, options = self._fetch_format_options(url)
        if not options:
            if show_error:
                self.root.after(0, lambda: self.fetch_btn.config(state="normal"))
                self.update_status("فشل في جلب الجودات")
                self.root.after(
                    0, lambda: messagebox.showerror(
                        "خطأ", ("حدث خطأ أثناء جلب الجودات:\n"
                                "يوتيوب رفض الطلب. افتح كروم أو إيدج، سجّل دخول يوتيوب مرة واحدة، "
                                "واقفل المتصفح، وبعدين جرّب تاني."
                                if _is_bot_check(self._last_fetch_error) else
                                "حدث خطأ أثناء جلب الجودات:\nتعذر الوصول للفيديو أو الموقع غير مدعوم")
                        + (("\n\nالتفاصيل: " + self._last_fetch_error)
                           if self._last_fetch_error else "")))
            else:
                # جلب أوتوماتيك من الإضافة: من غير نافذة خطأ — ساعات الرابط
                # ملف مباشر من غير امتداد (زي ZIP من GitHub) والتحميل هيشتغل عادي
                def _clear_combo():
                    self.available_qualities.clear()
                    self._qualities_url = None
                    self.quality_combo["values"] = []
                    self.quality_combo.set("")
                    self.fetch_btn.config(state="normal")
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

    def _download_media(self, job):
        url = job["url"]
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
            """يتنده لما معالج ما بعد التحميل يبدأ/يخلص — الدمج الحقيقي بس."""
            if d.get("postprocessor") == "Merger":
                if d.get("status") == "started":
                    self._merging = True
                    self._merge_start = time.time()
                    self._set_job_progress(job, "جاري دمج الصوت والصورة...", 100)
                    threading.Thread(target=self._merge_status_loop, args=(job,),
                                     daemon=True).start()
                elif d.get("status") == "finished":
                    self._merging = False

        def _run_download(opts):
            """ينزّل بـ yt-dlp، وبيجرّب كوكيز المتصفحات بالترتيب لحد ما ينجح."""
            last = None
            for _browser in _cookie_candidates(self._preferred_browser):
                try:
                    _opts = dict(opts)
                    if _browser:
                        _opts["cookiesfrombrowser"] = _browser
                    with yt_dlp.YoutubeDL(_opts) as ydl:
                        ydl.download([url])
                    if _browser and _browser[0] != self._preferred_browser:
                        self._preferred_browser = _browser[0]
                        self._save_window_state()
                    return
                except _Paused:
                    raise
                except Exception as _e:
                    last = _e
            if last is not None:
                raise last

        try:
            if ffmpeg_path:
                # المسار العادي: فيديو وصوت منفصلين ثم دمج بـ ffmpeg (مثبّت أو مضمّن مع البرنامج)
                ydl_opts = {
                    "format": format_code,
                    "outtmpl": os.path.join(self.save_path, "%(title)s.%(ext)s"),
                    "progress_hooks": [progress_hook],
                    "postprocessor_hooks": [pp_hook],
                    "merge_output_format": "mp4",
                    "noplaylist": True,
                    "playlist_items": "1",
                    "concurrent_fragment_downloads": min(self._parts_count(), 8),
                    "retries": 10,
                    "fragment_retries": 10,
                    "throttled_rate": "100K",
                    "ffmpeg_location": ffmpeg_path,
                    # الدمج بنسخ المسارات زي ما هي (من غير تحويل الصوت) — أسرع بكتير،
                    # والصوت أصلاً AAC (m4a) في أغلب فيديوهات يوتيوب
                    "postprocessor_args": {
                        "merger": ["-c:v", "copy", "-c:a", "copy"]
                    },
                    "quiet": True,
                }
                _run_download(ydl_opts)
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
                    "outtmpl": os.path.join(self.save_path, "%(title)s.%(ext)s"),
                    "progress_hooks": [progress_hook],
                    "noplaylist": True,
                    "playlist_items": "1",
                    "quiet": True,
                }
                try:
                    _run_download(ydl_opts)
                except _Paused:
                    raise
                except Exception as _e:
                    if _is_bot_check(str(_e)):
                        raise RuntimeError(
                            "يوتيوب رفض الطلب (Sign in to confirm you're not a bot).\n"
                            "افتح كروم أو إيدج، سجّل دخول يوتيوب، واقفل المتصفح، وبعدين جرّب تاني."
                        )
                    raise RuntimeError(
                        "مفيش ffmpeg مثبّت، والفيديو ده مفيهوش نسخة جاهزة (صوت+صورة مع بعض).\n"
                        "ثبّت ffmpeg من: Start > Mini IDM > Get ffmpeg"
                    )
        finally:
            self._merging = False

    def _merge_status_loop(self, job=None):
        """يحدّث سطر الحالة كل ثانيتين بوقت الدمج المنقضي لحد ما الدمج يخلص."""
        while self._merging:
            elapsed = int(time.time() - self._merge_start)
            text = f"جاري دمج الصوت والصورة... (مرّت {elapsed} ثانية)"
            if job is not None:
                self._set_job_progress(job, text, 100)
            else:
                self.update_status(text, 100)
            time.sleep(2)

    # امتدادات معروفة من نوع المحتوى — لما اللينك نفسه ملهوش امتداد
    _CT_EXT = {
        "application/zip": ".zip", "application/x-zip-compressed": ".zip",
        "application/x-rar-compressed": ".rar", "application/x-7z-compressed": ".7z",
        "application/pdf": ".pdf", "application/octet-stream": "",
        "application/vnd.android.package-archive": ".apk",
        "application/x-msdownload": ".exe", "application/x-msi": ".msi",
        "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
        "video/mp4": ".mp4", "audio/mpeg": ".mp3", "text/plain": ".txt",
    }

    def _direct_filename(self, url, head=None):
        """اسم ملف محترم للتحميل المباشر.

        المشكلة اللي كانت: لينكات زي
        codeload.github.com/user/repo/zip/refs/heads/main
        آخر جزء فيها "main" من غير امتداد، فالملف كان ينزل باسم main
        وويندوز ميعرفش يفتحه. هنا بنطلّع اسم مفهوم بامتداد صح."""
        # 1) لو السيرفر بعت اسم الملف في الهيدر، ده الأدق
        try:
            cd = (head.headers.get("content-disposition", "") if head is not None else "")
            if cd:
                m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I) or \
                    re.search(r'filename="?([^";]+)"?', cd, re.I)
                if m:
                    name = urllib.parse.unquote(m.group(1)).strip().strip('"')
                    name = os.path.basename(name.replace("\\", "/"))
                    if name and "." in name:
                        return self._safe_filename(name)
        except Exception:
            pass

        # 1b) لينكات التحميل الموقّعة (زي release-assets.githubusercontent.com)
        # بتحط اسم الملف في باراميتر response-content-disposition
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            for key in ("response-content-disposition", "rscd"):
                for val in qs.get(key, []):
                    m = re.search(r"filename\*=UTF-8''([^;]+)", val, re.I) or \
                        re.search(r'filename="?([^";]+)"?', val, re.I)
                    if m:
                        nm = os.path.basename(
                            urllib.parse.unquote(m.group(1)).replace("\\", "/")).strip().strip('"')
                        if nm and "." in nm:
                            return self._safe_filename(nm)
        except Exception:
            pass

        try:
            parsed = urllib.parse.urlparse(url)
            host = parsed.netloc.lower()
            path = parsed.path or ""
        except Exception:
            host, path = "", url.split("?")[0].split("#")[0]
        parts = [seg for seg in path.split("/") if seg]

        # 2) لينكات جيتهاب: نعمل اسم من اسم المستودع والفرع/الإصدار
        repo = branch = None
        if host.endswith("codeload.github.com"):
            if len(parts) >= 2:
                repo = parts[1]
            if "refs" in parts:
                idx = parts.index("refs")
                branch = "/".join(parts[idx + 1:]).replace("heads/", "").replace("tags/", "")
        elif host.endswith("github.com") and ("archive" in parts or "releases" in parts):
            if len(parts) >= 2:
                repo = parts[1]
            if "refs" in parts:
                idx = parts.index("refs")
                branch = "/".join(parts[idx + 1:]).replace("heads/", "").replace("tags/", "")
        if branch:
            # الفرع ممكن ييجي معاه الامتداد في اللينك (main.zip) — نشيله
            branch = re.sub(r"\.(zip|tar\.gz|tgz)$", "", branch, flags=re.I)
        if repo:
            ext = ".zip"
            if "tar.gz" in path:
                ext = ".tar.gz"
            elif "releases/download" in path and parts:
                last = parts[-1]
                if "." in last:
                    return self._safe_filename(last)
            name = repo + (("-" + branch) if branch else "") + ext
            return self._safe_filename(name)

        # 3) الاسم العادي لو له امتداد ومش رقم/كود غريب
        name = parts[-1] if parts else ""
        name = urllib.parse.unquote(name)
        if name and "." in name and not self._junk_name(name):
            return self._safe_filename(name)

        # 4) مفيش امتداد: نجيب الامتداد من نوع المحتوى
        ext = ""
        try:
            ctype = (head.headers.get("content-type", "") if head is not None else "")
            ctype = ctype.split(";")[0].strip().lower()
            ext = self._CT_EXT.get(ctype, "")
        except Exception:
            pass
        if self._junk_name(name):
            # اسم زي 54,067 أو GUID أو hash — ميفيدش المستخدم في حاجة
            name = self._host_label(url)
        if "." not in (name or ""):
            ext = ext or ".bin"   # أحسن من ملف من غير نوع خالص
        return self._safe_filename((name or "downloaded_file") + ext)

    def _looks_binary(self, name):
        """امتداد الملف بيقول إنه ملف حقيقي مش صفحة ويب؟"""
        low = (name or "").lower()
        return low.endswith(self.DIRECT_EXTS) and not low.endswith((".html", ".htm", ".txt"))

    def _is_html_bytes(self, path):
        """أول بايتات الملف شكلها صفحة ويب؟ (لينكات زي /dl/ بترجع صفحة مش ملف)"""
        try:
            with open(path, "rb") as f:
                head = f.read(512).lstrip().lower()
            return head.startswith(b"<!doctype html") or head.startswith(b"<html")
        except OSError:
            return False

    def _junk_name(self, name):
        """هل الاسم مجرد رقم أو كود مش مفهوم؟ (زي 54067 أو GUID أو hash)"""
        if not name:
            return True
        base = os.path.splitext(name)[0]
        if not re.search(r"[A-Za-z]", base):
            return True
        if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", base):
            return True
        if re.fullmatch(r"[0-9a-fA-F]{16,}", base):
            return True
        return False

    def _host_label(self, url):
        """اسم معقول من اسم الموقع — آخر حل لو مفيش أي اسم ملف."""
        try:
            host = urllib.parse.urlparse(url).netloc.lower()
            host = host.split(":")[0]
            labels = [x for x in host.split(".") if x and x not in
                      ("www", "com", "net", "org", "ar", "en", "download", "files", "dl")]
            return labels[0] if labels else "download"
        except Exception:
            return "download"

    def _safe_filename(self, name):
        """يشيل الحروف اللي ويندوز مبيسمحش بيها في اسم الملف."""
        name = re.sub(r'[\\/:*?"<>|]+', "_", name).strip(" .")
        return name or "downloaded_file"

    # ===== محرك التحميل المباشر (2.5) =====
    def _head_or_probe(self, url, hdrs=None):
        """HEAD عادي؛ لو الموقع رفضه نجرب طلب صغير بـ Range."""
        hdrs = dict(hdrs or {})
        try:
            h = requests.head(url, allow_redirects=True, timeout=20, headers=hdrs)
            if h.status_code < 400:
                return h
        except Exception:
            pass
        return requests.get(url, headers=dict(hdrs, **{"Range": "bytes=0-0"}),
                            stream=True, timeout=20)

    @staticmethod
    def _fmt_eta(seconds):
        try:
            seconds = int(max(0, seconds))
        except Exception:
            return "?"
        if seconds < 60:
            return f"{seconds} ث"
        if seconds < 3600:
            return f"{seconds // 60}:{seconds % 60:02d} د"
        return f"{seconds // 3600}:{(seconds % 3600) // 60:02d} س"

    def _report_progress(self, job, done, total, prefix=""):
        """الواجهة بتتحدث 10 مرات في الثانية بالكتير — مش مع كل قراءة."""
        now = time.time()
        st = job.setdefault("_speed", {"t0": now, "b0": done, "ui": 0.0})
        speed = max(done - st["b0"], 0) / max(now - st["t0"], 0.001)
        if now - st["ui"] < 0.1:
            return
        st["ui"] = now
        job["speed"] = speed
        if total > 0:
            pct = done / total * 100.0
            txt = (f"{prefix}{pct:.1f}% — {done / 1048576.0:.1f}/"
                   f"{total / 1048576.0:.1f} ميجا — {speed / 1048576.0:.2f} ميجا/ث")
            if speed > 0:
                txt += f" — باقي {self._fmt_eta((total - done) / speed)}"
        else:
            pct = 0.0
            txt = f"{prefix}{done / 1048576.0:.1f} ميجا — {speed / 1048576.0:.2f} ميجا/ث"
        # ملحوظة عدد الاتصالات المتكيّف (لو موجودة) بتفضل معروضة مع التقدم
        note = job.get("_conn_note")
        if note:
            txt += " — " + note
        self._set_job_progress(job, txt, pct)

    def _throttle(self, window, nbytes, limit):
        """حد السرعة: نوزّع الحد على الأجزاء وننام لو سبقنا."""
        if not limit:
            return
        window["bytes"] += nbytes
        want = window["bytes"] / float(limit)
        spent = time.time() - window["t"]
        if want > spent:
            time.sleep(min(want - spent, 0.5))
        elif spent > 1.0:
            window["bytes"] = 0
            window["t"] = time.time()

    def _load_part_state(self, state_path, url, total):
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                st = json.load(f)
            if (st.get("url") == url and int(st.get("total") or 0) == total
                    and st.get("parts")):
                return st
        except Exception:
            pass
        return None

    def _save_part_state(self, state_path, url, total, parts):
        try:
            tmp = state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"url": url, "total": total, "parts": parts}, f)
            os.replace(tmp, state_path)
        except Exception:
            pass

    def _finish_part_file(self, job, filepath, part_path, state_path, total):
        """مش بنعتبر التحميل خلص غير لما حجم .part يساوي الحجم الكامل."""
        got = os.path.getsize(part_path) if os.path.exists(part_path) else 0
        if total > 0 and got != total:
            raise RuntimeError(f"الملف ناقص: {got} من {total} بايت")
        if self._looks_binary(os.path.basename(filepath)) and self._is_html_bytes(part_path):
            for _p in (part_path, state_path):
                try:
                    os.remove(_p)
                except OSError:
                    pass
            raise RuntimeError(
                "اللي نزل ده صفحة ويب مش الملف نفسه.\n"
                "افتح اللينك في المتصفح ودوس زرار التحميل، أو انسخ لينك الملف مباشرة.")
        try:
            if os.path.exists(filepath):
                os.remove(filepath)
        except OSError:
            pass
        os.replace(part_path, filepath)
        try:
            moved = self._move_to_category(filepath)
            if moved:
                filepath = moved
                job["saved_path"] = moved
        except Exception as e:
            self._log_error("category move failed: " + str(e))
        try:
            os.remove(state_path)
        except OSError:
            pass
        job["progress"] = 100.0
        job["status_text"] = "اكتمل ✅"

    def _resolve_from_html(self, url, hdrs=None):
        """لو اللينك صفحة ويب، بندور جواها على لينك الملف الحقيقي ونرجّعه."""
        try:
            r = requests.get(url, headers=dict(hdrs or {}), timeout=20)
            html = r.text[:500000]
            base = r.url
        except Exception:
            return None
        wanted = urllib.parse.unquote(url.split("?")[0].rstrip("/").split("/")[-1]).lower()
        cands = re.findall(r'href=["\']([^"\']+)["\']', html, re.I)
        best, best_score = None, 0
        for href in cands:
            href = href.strip()
            low = href.lower()
            if not href or low.startswith(("#", "javascript:", "mailto:", "data:")):
                continue
            full = urllib.parse.urljoin(base, href)
            if full == url or not full.startswith(("http://", "https://")):
                continue
            path = urllib.parse.urlparse(full).path.lower()
            if path.endswith((".html", ".htm", ".css", ".js")):
                continue
            score = 0
            if path.endswith(self.DIRECT_EXTS):
                score += 4
            if "/dl/" in path or "download" in path or "/get/" in path:
                score += 3
            name = urllib.parse.unquote(path.rstrip("/").split("/")[-1]).lower()
            if wanted and name == wanted:
                score += 2
            if score > best_score:
                best, best_score = full, score
        return best if best_score >= 4 else None

    def _download_direct_file(self, job, num_threads=None):
        """تحميل ملف مباشر: أجزاء متوازية + ملف .part + تسجيل مكان كل جزء،
        فالاستكمال بعد الإيقاف بيكمّل من مكانه بدل ما يبدأ من الأول."""
        if num_threads is None:
            num_threads = self._parts_count()
        url = job["url"]
        job["_conn_note"] = ""
        hdrs = dict(job.get("headers") or {})
        head = self._head_or_probe(url, hdrs)
        total = int(head.headers.get("content-length") or 0)
        ranges = (head.headers.get("accept-ranges") or "").lower()
        filename = self._direct_filename(url, head)
        if self._junk_name(filename):
            try:
                probe = requests.get(url, headers=dict(hdrs, **{"Range": "bytes=0-0"}),
                                     stream=True, timeout=15)
                better = self._direct_filename(url, probe)
                probe.close()
                if not self._junk_name(better):
                    filename = better
            except Exception:
                pass
        ctype = (head.headers.get("content-type") or "").lower()
        if "text/html" in ctype and self._looks_binary(filename):
            hops = int(job.get("_resolve_hops") or 0)
            if hops < 3:
                real = self._resolve_from_html(url, hdrs)
                if real and real != url:
                    job["_resolve_hops"] = hops + 1
                    job["url"] = real
                    job["status_text"] = "لقيت لينك الملف جوه الصفحة — بحاول تاني"
                    return self._download_direct_file(job, num_threads)
            raise RuntimeError(
                "اللينك ده صفحة ويب مش ملف مباشر.\n"
                "افتح اللينك في المتصفح ودوس زرار التحميل، أو انسخ لينك الملف نفسه.")

        filepath = os.path.join(self.save_path, filename)
        part_path = filepath + ".part"
        state_path = filepath + ".part.json"
        job["title"] = filename

        if os.path.exists(filepath) and not os.path.exists(part_path):
            if total > 0 and os.path.getsize(filepath) >= total:
                job["progress"] = 100.0
                job["status_text"] = "الملف موجود بالكامل"
                return

        if ranges != "bytes" or (total and total < 1024 * 1024):
            self._download_single_part(job, filepath, part_path, hdrs, total)
            return
        self._download_multi_part(job, filepath, part_path, state_path, hdrs,
                                  total, num_threads)

    def _download_single_part(self, job, filepath, part_path, hdrs, total):
        """خيط واحد، مع استكمال من .part لو موجود."""
        start_from = os.path.getsize(part_path) if os.path.exists(part_path) else 0
        if total and start_from >= total:
            self._finish_part_file(job, filepath, part_path, part_path + ".json", total)
            return
        sess = requests.Session()
        h = dict(hdrs)
        if start_from:
            h["Range"] = f"bytes={start_from}-"
        resp = sess.get(job["url"], headers=h, stream=True, timeout=20)
        if start_from and resp.status_code != 206:
            start_from = 0
            resp = sess.get(job["url"], headers=hdrs, stream=True, timeout=20)
        resp.raise_for_status()
        total = total or int(resp.headers.get("content-length") or 0)
        done = start_from
        job["_speed"] = {"t0": time.time(), "b0": done, "ui": 0.0}
        window = {"bytes": 0, "t": time.time()}
        try:
            with open(part_path, "ab" if start_from else "wb") as f:
                for data in resp.iter_content(chunk_size=131072):
                    if job["pause_event"].is_set():
                        raise _Paused()
                    if not data:
                        continue
                    f.write(data)
                    done += len(data)
                    self._report_progress(job, done, total, "جاري التحميل: ")
                    self._throttle(window, len(data), self._speed_limit)
        finally:
            resp.close()
        self._finish_part_file(job, filepath, part_path, part_path + ".json", total)

    def _adaptive_state(self, total, nparts):
        """حالة تكييف عدد الاتصالات — None يعني التكييف مش هيفيد في التحميل ده.

        بنوقّفه في تلات حالات:
        - في حد سرعة مضبوط: إحنا اللي بنحدد السرعة مش السيرفر، فالقياس مالوش معنى.
        - الملف صغير: بيخلص قبل ما نقيس أصلًا.
        - المستخدم اختار ١٦ أو أكتر بنفسه: مفيش مكان نزوّد فيه، فبنسيبه على اختياره.
        """
        if self._speed_limit:
            return None
        if total < ADAPTIVE_MIN_SIZE:
            return None
        try:
            start = max(1, min(int(nparts or 1), ADAPTIVE_MAX_CONNECTIONS))
        except (TypeError, ValueError):
            start = 8
        if start >= ADAPTIVE_MAX_CONNECTIONS:
            return None
        return _adaptive_new_state(start, ADAPTIVE_MAX_CONNECTIONS)

    @staticmethod
    def _adaptive_note(state, conns=None):
        """نص بيقول للمستخدم إن الحد من ناحية الموقع/الشبكة مش من البرنامج.
        بيرجع فاضي لو وقفنا عشان سقفنا إحنا، أو لو التحميل مخلصش قبل ما نحكم."""
        if not state:
            return ""
        if state.get("pushback"):
            n = conns or state.get("conns") or state.get("best_conns")
            return f"الموقع رفض اتصالات زيادة — سايبينه على {n} اتصال"
        if state.get("stop_reason") != "no-gain":
            return ""
        mb = (state.get("max_speed") or state.get("best_speed") or 0.0) / 1048576.0
        return (f"الموقع مش بيدي أكتر من {mb:.2f} ميجا/ث — زيادة الاتصالات مش هتفيد"
                f" (ثبّتنا على {state.get('best_conns')} اتصال)")

    def _download_multi_part(self, job, filepath, part_path, state_path, hdrs,
                             total, nparts):
        """تقسيم ذكي زي IDM: أي اتصال يخلص، ياخد أكبر جزء متبقي ويتقسم نصين،
        فمفيش جزء بطيء بيعطّل التحميل كله. الحالة بتتحفظ فالتوقيف والاستكمال شغالين.

        من 3.11 عدد الاتصالات نفسه بيتكيّف: بنقيس السرعة الكلية كل نافذة قصيرة،
        ونزوّد اتصال واحد طالما السرعة بتزيد فعلًا (لحد سقف ١٦)، وأول ما الزيادة
        تبطّل تفرق بنثبّت على أفضل عدد ونرجّع الباقي."""
        st = self._load_part_state(state_path, job["url"], total)
        resumed = bool(st)
        if resumed:
            segs = st["parts"]
            for _s in segs:
                _s["active"] = False
        else:
            segs = []
            chunk = total // nparts
            for i in range(nparts):
                start = i * chunk
                end = total - 1 if i == nparts - 1 else start + chunk - 1
                segs.append({"start": start, "end": end, "done": start})
            with open(part_path, "wb") as f:
                f.truncate(total)
            self._save_part_state(state_path, job["url"], total, segs)

        # أصغر جزء يستاهل التقسيم، وأقصى عدد أجزاء في نفس الوقت
        # (سايبين مكان للسقف بتاع الاتصالات عشان التكييف يلاقي شغل يوزّعه)
        min_chunk = max(256 * 1024, total // (nparts * 8))
        max_segs = max(nparts * 4, nparts + 4, ADAPTIVE_MAX_CONNECTIONS + 4)

        already = sum(max(0, s["done"] - s["start"]) for s in segs)
        job["_speed"] = {"t0": time.time(), "b0": already, "ui": 0.0}
        job["_conn_note"] = ""
        if resumed and already:
            job["status_text"] = f"استكمال من {already / 1048576.0:.1f} ميجا"

        lock = threading.Lock()
        counter = {"n": 0, "bytes": 0}
        # conns["limit"] = عدد الاتصالات المسموح بيها دلوقتي، alive = الشغالين فعلًا
        conns = {"limit": max(1, int(nparts)), "alive": 0}
        adapt = self._adaptive_state(total, nparts)
        if adapt:
            conns["limit"] = adapt["start"]
        abort = {"exc": None}
        done_event = threading.Event()
        threads = []

        def next_segment():
            """أكبر جزء متبقي مش شغال عليه حد. التقسيم بيحصل على الأجزاء
            السايبة بس — لو قسّمنا جزء شغال عليه اتصال، الاتنين بيكتبوا في نفس
            المكان والعدّاد بيرجع لورا (اللي كان بيخلي شريط التقدم يترعش)."""
            seg = None
            for s in segs:
                if s.get("active") or s["done"] > s["end"]:
                    continue
                if seg is None or (s["end"] - s["done"]) > (seg["end"] - seg["done"]):
                    seg = s
            if seg is None:
                return None
            left = seg["end"] - seg["done"] + 1
            if left > min_chunk and len(segs) < max_segs:
                mid = seg["done"] + left // 2
                segs.append({"start": mid, "end": seg["end"], "done": mid,
                             "active": False})
                seg["end"] = mid - 1
            seg["active"] = True
            return seg

        def worker():
            sess = requests.Session()
            try:
                while True:
                    with lock:
                        if abort["exc"] is not None:
                            return
                        if conns["alive"] > conns["limit"]:
                            # اتصال زيادة بعد ما الزيادة بطلت تفيد — بنرجّعه
                            return
                        seg = next_segment()
                        if seg is None:
                            return
                        pos = seg["done"]
                        end_byte = seg["end"]
                        limit_now = conns["limit"]
                    # حد السرعة بيتوزّع على الاتصالات الشغالة فعلًا
                    per_part = (self._speed_limit / float(max(1, limit_now))
                                if self._speed_limit else 0)
                    attempt = 0
                    while True:
                        try:
                            resp = sess.get(
                                job["url"],
                                headers=dict(hdrs, **{"Range": f"bytes={pos}-{end_byte}"}),
                                stream=True, timeout=20)
                            if resp.status_code != 206:
                                code = resp.status_code
                                resp.close()
                                if code == 200:
                                    # السيرفر رجّع الملف كله: مش بيدعم Range
                                    raise RuntimeError("no-range")
                                if code in (403, 429, 503) and adapt is not None:
                                    # بيرفض اتصالات زيادة: بنوقف الزيادة عند عدد أقل،
                                    # والاتصال الزيادة بيسيب الجزء لغيره ويخرج
                                    with lock:
                                        alive_now = conns["alive"]
                                        adapt["cap"] = max(1, min(adapt["cap"],
                                                                  alive_now - 1))
                                        conns["limit"] = max(1, min(conns["limit"],
                                                                    adapt["cap"]))
                                        adapt["pushback"] = True
                                    if alive_now > 1:
                                        raise _ConnRefused()
                                raise RuntimeError(f"http {code}")
                            resp.raise_for_status()
                            window = {"bytes": 0, "t": time.time()}
                            try:
                                with open(part_path, "r+b") as f:
                                    f.seek(pos)
                                    for data in resp.iter_content(chunk_size=131072):
                                        if job["pause_event"].is_set():
                                            raise _Paused()
                                        if abort["exc"] is not None:
                                            raise _Aborted()
                                        if not data:
                                            continue
                                        f.write(data)
                                        pos = min(pos + len(data), end_byte + 1)
                                        with lock:
                                            seg["done"] = pos
                                            counter["n"] += 1
                                            counter["bytes"] += len(data)
                                            done_now = sum(
                                                max(0, min(x["done"], x["end"] + 1) - x["start"])
                                                for x in segs)
                                            if counter["n"] % 8 == 0:
                                                self._save_part_state(
                                                    state_path, job["url"], total, segs)
                                        self._report_progress(
                                            job, done_now, total,
                                            f"تحميل متعدد ({conns['limit']} اتصال): ")
                                        self._throttle(window, len(data), per_part)
                            finally:
                                resp.close()
                            with lock:
                                seg["active"] = False
                            break
                        except (_Paused, _Aborted):
                            with lock:
                                seg["active"] = False
                            raise
                        except _ConnRefused:
                            with lock:
                                seg["active"] = False
                            return
                        except RuntimeError as e:
                            if str(e) == "no-range":
                                with lock:
                                    seg["active"] = False
                                raise
                            attempt += 1
                            if attempt >= 4:
                                with lock:
                                    seg["active"] = False
                                raise
                            time.sleep(min(2 ** attempt, 8))
            except BaseException as e:   # noqa: BLE001 — بنرفع الخطأ الأول زي ما هو
                with lock:
                    if abort["exc"] is None:
                        abort["exc"] = e
            finally:
                with lock:
                    conns["alive"] -= 1
                    if conns["alive"] <= 0:
                        done_event.set()

        def spawn_worker():
            with lock:
                if conns["alive"] >= conns["limit"]:
                    return False
                conns["alive"] += 1
            th = threading.Thread(target=worker, daemon=True)
            threads.append(th)
            th.start()
            return True

        def measure_window(seconds):
            """السرعة الكلية (بايت/ث) في نافذة قياس — بتقف بدري لو التحميل خلص."""
            with lock:
                before = counter["bytes"]
            t0 = time.time()
            done_event.wait(seconds)
            with lock:
                got = counter["bytes"] - before
            return got / max(time.time() - t0, 0.001)

        def adapt_loop():
            """نقيس ونعدّل عدد الاتصالات. أول نافذة خط أساس بس، وبعدها قرار كل نافذة."""
            done_event.wait(ADAPTIVE_WARMUP_SECONDS)
            _adaptive_conns_step(adapt, conns["limit"], measure_window(ADAPTIVE_WINDOW_SECONDS))
            while not done_event.is_set():
                speed = measure_window(ADAPTIVE_WINDOW_SECONDS)
                if done_event.is_set():
                    break
                action, want = _adaptive_conns_step(adapt, conns["limit"], speed)
                job["_conn_note"] = self._adaptive_note(adapt, conns["limit"])
                if action == "grow":
                    with lock:
                        conns["limit"] = max(1, min(int(want), adapt["cap"]))
                    spawn_worker()
                elif action == "settle":
                    with lock:
                        conns["limit"] = max(1, min(int(want), adapt["cap"]))
                    # الاتصالات الزيادة بتخرج لوحدها أول ما تخلص الجزء اللي في إيدها
                    break

        try:
            for _ in range(conns["limit"]):
                spawn_worker()
            if adapt:
                try:
                    adapt_loop()
                except Exception as e:   # القياس عمره ما يفشّل التحميل نفسه
                    self._log_error("adaptive connections failed: " + str(e))
            # بنستنى الاتصالات كلها تقفل قبل أي استكمال أو رجوع لتحميل عادي،
            # عشان مفيش اتنين يكتبوا في نفس الملف
            done_event.wait()
            for th in threads:
                th.join(timeout=30)
            if any(th.is_alive() for th in threads):
                # عمرها ما المفروض تحصل: اتصال لسه بيكتب في الملف. بنفشّل
                # المحاولة بدل ما نسلّم ملف ممكن يكون ناقص أو متلخبط.
                raise RuntimeError("اتصالات التحميل ما قفلتش في الوقت المناسب")
        finally:
            self._save_part_state(state_path, job["url"], total, segs)

        exc = abort.get("exc")
        if isinstance(exc, RuntimeError) and str(exc) == "no-range":
            self._set_job_progress(
                job, "السيرفر لا يدعم التحميل المتعدد — تحويل للتحميل العادي", 0)
            try:
                if os.path.exists(part_path):
                    os.remove(part_path)
                if os.path.exists(state_path):
                    os.remove(state_path)
            except OSError:
                pass
            self._download_single_part(job, filepath, part_path, hdrs, total)
            return
        if exc is not None:
            raise exc

        self._finish_part_file(job, filepath, part_path, state_path, total)


def _already_running():
    """هل فيه نسخة من البرنامج شغالة دلوقتي؟ لو أيوه بنطلب منها تظهر وبنخرج.
    بنجرّب كام مرة لأن النسخة اللي بتفتح مع ويندوز ممكن تكون لسه بتقوم."""
    body = b""
    for _attempt in range(4):
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:%d/ping" % DownloadManagerApp.EXTENSION_PORT,
                    timeout=1.5) as resp:
                body = resp.read(200)
            break
        except Exception:
            body = b""
            time.sleep(0.4)
    if b"Mini IDM" not in body:
        return False
    # لو اللي بيرد نسخة مستخدم تاني على نفس الجهاز، مش بتخصنا — كل مستخدم له نسخته
    try:
        _data = json.loads(body.decode("utf-8", "replace"))
    except Exception:
        _data = {}
    _me = _this_user()
    _other = _data.get("user") or ""
    if _me and _other and _me.lower() != _other.lower():
        return False
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/show" % DownloadManagerApp.EXTENSION_PORT,
                               timeout=1.5).read()
    except Exception:
        pass
    return True


if __name__ == "__main__":
    try:
        # نشتغل من مجلد قابل للكتابة (مش مجلد البرنامج نفسه، لأنه في Program Files
        # ومش مسموح للبرنامج يكتب فيه — yt-dlp بيكتب ملفات مؤقتة في المجلد الحالي)
        _work = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                             "MiniIDM")
        os.makedirs(_work, exist_ok=True)
        os.chdir(_work)
    except Exception:
        try:
            os.chdir(os.path.expanduser("~"))
        except Exception:
            pass
    _args = [a.lower() for a in sys.argv[1:]]
    _start_min = ("--minimized" in _args) or ("--startup" in _args)
    if _already_running():
        sys.exit(0)
    root = tk.Tk()
    app = DownloadManagerApp(root)
    if _start_min:
        root.after(700, app._hide_to_tray)
    if os.name == "nt":
        root.after(1500, lambda: app._install_ffmpeg_async(True, startup=True))
    root.mainloop()
