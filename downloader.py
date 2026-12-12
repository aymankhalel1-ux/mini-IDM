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

        # طابور التحميلات: قائمة مهام + عامل خلفي بينزّلها واحدة ورا التانية
        self.jobs = []
        self._job_counter = 0
        self._active_job = None
        self._queue_lock = threading.Lock()
        self._ui_refresh_pending = False
        threading.Thread(target=self._queue_worker, daemon=True).start()

        # مستمع محلي لإضافة المتصفح: بيستقبل روابط من الإضافة على نفس الجهاز بس
        self._extension_listener_on = False
        threading.Thread(target=self._start_extension_listener, daemon=True).start()

        self._build_ui()
        # استرجاع حالة النافذة والقايمة من آخر مرة (الحجم، التكبير، إخفاء القايمة)
        self._apply_saved_state()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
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

    def is_youtube_url(self, url):
        return "youtube.com" in url or "youtu.be" in url

    # امتدادات الملفات المباشرة — الروابط دي تنزل بالتحميل المتعدد مش بأداة الفيديو
    DIRECT_EXTS = (".mp4", ".mp3", ".mkv", ".webm", ".avi", ".mov", ".zip", ".rar", ".7z",
                   ".exe", ".msi", ".apk", ".pdf", ".doc", ".docx", ".xls", ".xlsx",
                   ".ppt", ".pptx", ".jpg", ".jpeg", ".png", ".gif", ".iso", ".tar", ".gz")

    def _looks_like_direct_file(self, url):
        path = url.split("?")[0].split("#")[0].lower()
        return path.endswith(self.DIRECT_EXTS)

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
        url = job["url"]
        if self._looks_like_direct_file(url):
            self._download_direct_file(job)
        elif self.is_youtube_url(url) or self._probe_media(url):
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
        self._save_window_state()
        self.root.destroy()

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

        try:
            if ffmpeg_path:
                # المسار العادي: فيديو وصوت منفصلين ثم دمج بـ ffmpeg (مثبّت أو مضمّن مع البرنامج)
                ydl_opts = {
                    "format": format_code,
                    "outtmpl": os.path.join(self.save_path, "%(title)s.%(ext)s"),
                    "progress_hooks": [progress_hook],
                    "postprocessor_hooks": [pp_hook],
                    "merge_output_format": "mp4",
                    "concurrent_fragment_downloads": self._parts_count(),
                    "ffmpeg_location": ffmpeg_path,
                    # الدمج بنسخ المسارات زي ما هي (من غير تحويل الصوت) — أسرع بكتير،
                    # والصوت أصلاً AAC (m4a) في أغلب فيديوهات يوتيوب
                    "postprocessor_args": {
                        "merger": ["-c:v", "copy", "-c:a", "copy"]
                    },
                    "quiet": True,
                }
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
                    "outtmpl": os.path.join(self.save_path, "%(title)s.%(ext)s"),
                    "progress_hooks": [progress_hook],
                    "quiet": True,
                }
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

    def _download_direct_file(self, job, num_threads=None):
        """تحميل ملف مباشر — مع استئناف لو فيه جزء نازل قبل كده، وإيقاف مؤقت.
        عدد الأجزاء من إعداد المستخدم (افتراضياً 8)."""
        if num_threads is None:
            num_threads = self._parts_count()
        url = job["url"]
        head = requests.head(url, allow_redirects=True, timeout=15)
        total_size = int(head.headers.get("content-length", 0))
        accept_ranges = head.headers.get("accept-ranges", "").lower()

        filename = url.split("/")[-1].split("?")[0] or "downloaded_file"
        filepath = os.path.join(self.save_path, filename)
        job["title"] = filename

        existing = os.path.getsize(filepath) if os.path.exists(filepath) else 0
        if total_size > 0 and existing >= total_size:
            # الملف موجود كامل أصلاً — مفيش حاجة تنزل
            job["progress"] = 100.0
            return
        if existing > 0 and accept_ranges == "bytes" and total_size > 0:
            # استئناف: نكمّل من مكان ما وقفنا (بخيط واحد عشان نضمن سلامة الملف)
            self._download_single_thread(job, filepath, start_from=existing,
                                         total_size=total_size)
            return

        if accept_ranges != "bytes" or total_size < 1024 * 1024:
            self._download_single_thread(job, filepath)
            return

        with open(filepath, "wb") as f:
            f.truncate(total_size)

        downloaded_size = 0
        lock = threading.Lock()
        chunk_size = total_size // num_threads

        def download_part(start, end):
            nonlocal downloaded_size
            headers = {"Range": f"bytes={start}-{end}"}
            response = requests.get(url, headers=headers, stream=True, timeout=20)
            if response.status_code != 206:
                # السيرفر تجاهل طلب الـ Range وبعت الملف كامل — نوقف ونحوّل للتحميل العادي
                raise RuntimeError("no-range")
            response.raise_for_status()

            with open(filepath, "r+b") as f:
                f.seek(start)
                for data in response.iter_content(chunk_size=16384):
                    if job["pause_event"].is_set():
                        raise _Paused()
                    if data:
                        f.write(data)
                        with lock:
                            downloaded_size += len(data)
                            percent = (downloaded_size / total_size) * 100
                            self._set_job_progress(
                                job,
                                f"تحميل متعدد ({num_threads} أجزاء): {percent:.1f}% "
                                f"({downloaded_size // 1024} KB / {total_size // 1024} KB)",
                                percent,
                            )

        try:
            with ThreadPoolExecutor(max_workers=num_threads) as executor:
                futures = []
                for i in range(num_threads):
                    start = i * chunk_size
                    end = total_size - 1 if i == num_threads - 1 else (start + chunk_size - 1)
                    futures.append(executor.submit(download_part, start, end))

                for future in futures:
                    future.result()
        except RuntimeError as e:
            if str(e) == "no-range":
                self._set_job_progress(job, "السيرفر لا يدعم التحميل المتعدد، جاري التحميل العادي...", 0)
                self._download_single_thread(job, filepath)
                return
            raise

    def _download_single_thread(self, job, filepath, start_from=0, total_size=0):
        """تحميل بخيط واحد — مع استئناف من start_from لو السيرفر بيدعم Range."""
        headers = {}
        if start_from > 0:
            headers["Range"] = f"bytes={start_from}-"
        response = requests.get(job["url"], headers=headers, stream=True, timeout=15)
        if start_from > 0 and response.status_code != 206:
            # السيرفر تجاهل الـ Range وبعت الملف كامل — نبدأ من الأول
            return self._download_single_thread(job, filepath, start_from=0, total_size=0)
        response.raise_for_status()
        total = total_size or int(response.headers.get("content-length", 0))
        downloaded_size = start_from

        mode = "ab" if start_from > 0 else "wb"
        with open(filepath, mode) as file:
            for chunk in response.iter_content(chunk_size=8192):
                if job["pause_event"].is_set():
                    raise _Paused()
                if chunk:
                    file.write(chunk)
                    downloaded_size += len(chunk)
                    if total > 0:
                        percent = (downloaded_size / total) * 100
                        self._set_job_progress(job, f"جاري التحميل: {percent:.1f}%", percent)


if __name__ == "__main__":
    root = tk.Tk()
    app = DownloadManagerApp(root)
    root.mainloop()
