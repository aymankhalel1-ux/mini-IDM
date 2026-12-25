"""اختبارات أساسية لـ Mini IDM — تشتغل من غير فتح الواجهة.

    python -m unittest discover -s tests -v
"""
import os
import sys
import types
import unittest

# --- بديل بسيط لـ tkinter، بنستخدمه دايمًا مش بس لما tkinter ناقص ---
# كده الاختبارات مش محتاجة شاشة، ونتيجتها واحدة على أي جهاز أو سيرفر
# (على GitHub Actions tkinter موجود لكن مفيش default root فكان بيقع).
class _Any:
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, name):
        return lambda *a, **k: None


tk = types.ModuleType("tkinter")
for name in ("Tk", "Toplevel", "Menu", "StringVar", "BooleanVar", "IntVar",
             "Frame", "Label", "Canvas", "PhotoImage", "Text"):
    setattr(tk, name, _Any)
tk.END = "end"
sys.modules["tkinter"] = tk

ttk = types.ModuleType("tkinter.ttk")
for name in ("Frame", "Label", "Button", "Entry", "Combobox", "Treeview",
             "Progressbar", "LabelFrame", "Notebook", "Style", "Scrollbar",
             "Checkbutton"):
    setattr(ttk, name, _Any)
sys.modules["tkinter.ttk"] = ttk

for sub in ("filedialog", "messagebox", "font", "simpledialog"):
    _mod = types.ModuleType("tkinter." + sub)

    class _Mod:
        def __getattr__(self, name):
            return _Any

    sys.modules["tkinter." + sub] = _Mod()

try:
    import requests  # noqa: F401
except Exception:  # pragma: no cover
    rq = types.ModuleType("requests")
    rq.get = lambda *a, **k: None
    sys.modules["requests"] = rq

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import downloader as app  # noqa: E402


class TestUrlDetection(unittest.TestCase):
    def test_video_and_file_links(self):
        for url in ("https://www.youtube.com/watch?v=abc",
                    "https://youtu.be/abc",
                    "https://example.com/a.mp4",
                    "https://example.com/report.pdf",
                    "https://cdn.example.com/a.zip?token=1"):
            self.assertTrue(app._looks_downloadable(url), url)

    def test_plain_pages_ignored(self):
        for url in ("https://example.com/page.html",
                    "https://news.bbc.com/story",
                    "ftp://x/y.mp4",
                    "not a url",
                    ""):
            self.assertFalse(app._looks_downloadable(url), url)


class TestNormalizeVideoUrl(unittest.TestCase):
    def setUp(self):
        self.fake = type("F", (), {
            "_normalize_video_url": app.DownloadManagerApp._normalize_video_url})()
        self.norm = self.fake._normalize_video_url

    def test_playlist_parameter_is_dropped(self):
        self.assertEqual(
            self.norm("https://www.youtube.com/watch?v=abc123&list=PLxyz&index=4"),
            "https://www.youtube.com/watch?v=abc123")

    def test_short_and_live_links(self):
        self.assertEqual(self.norm("https://youtu.be/abc123?t=10"),
                         "https://www.youtube.com/watch?v=abc123")
        self.assertEqual(self.norm("https://www.youtube.com/shorts/abc123"),
                         "https://www.youtube.com/watch?v=abc123")
        self.assertEqual(self.norm("https://www.youtube.com/live/abc123?feature=share"),
                         "https://www.youtube.com/watch?v=abc123")

    def test_other_urls_untouched(self):
        for url in ("https://example.com/file.zip", "https://www.youtube.com/@channel"):
            self.assertEqual(self.norm(url), url)


class TestCategories(unittest.TestCase):
    def test_mapping(self):
        cases = {"movie.mp4": "فيديو", "song.mp3": "صوت", "pack.zip": "مضغوط",
                 "setup.exe": "برامج", "doc.pdf": "مستندات", "pic.jpg": "صور",
                 "weird.xyz": "ملفات أخرى", "noext": "ملفات أخرى"}
        for name, expected in cases.items():
            self.assertEqual(app._category_for(name), expected, name)


class TestApiAuth(unittest.TestCase):
    """من غير كود ربط (3.11.5): القبول على الـ Origin بس — طلبات إضافة
    المتصفح أو أداة محلية من غير Origin، وترفض أي صفحة ويب عادية."""

    class Handler:
        def __init__(self, path, headers):
            self.path = path
            self.headers = headers

    def setUp(self):
        # النسخة دي بتفحص منطق الأصل والتوكن بس، فبنستغنى عن فحص المعدّل والمنفذ
        D = app.DownloadManagerApp
        self.fake = type("F", (), {
            "_api_auth_ok": D._api_auth_ok,
            "_api_origin_ok": D._api_origin_ok,
            "_token_ok": D._token_ok,
            "_source_key": D._source_key,
            "_set_api_token": lambda self, t: setattr(self, "_api_token", t),
            "_note_reject": lambda self, src: None,
            "_rate_ok": lambda self, bucket="other", source="local": True,
            "_api_token": None,
            "EXTENSION_PORT": D.EXTENSION_PORT,
        })()

    def check(self, path, headers):
        return self.fake._api_auth_ok(self.Handler(path, headers))

    def test_extension_origin_accepted(self):
        self.assertTrue(self.check("/add?url=x", {"Origin": "chrome-extension://abc"}))
        self.assertTrue(self.check("/add?url=x", {"Origin": "moz-extension://xyz"}))

    def test_local_tool_without_origin_accepted(self):
        self.assertTrue(self.check("/add?url=x", {}))
        self.assertTrue(self.check("/check", {}))

    def test_web_page_origins_rejected(self):
        self.assertFalse(self.check("/add?url=x", {"Origin": "https://evil.example"}))
        self.assertFalse(self.check("/add?url=x", {"Origin": "https://www.youtube.com"}))
        self.assertFalse(self.check("/add?url=x", {"Origin": "null"}))

    def test_subresource_requests_without_origin_rejected(self):
        # <img src="http://127.0.0.1:8765/add?..."> مبعتش Origin، بس Sec-Fetch-Site ماليها
        self.assertFalse(self.check("/add?url=x", {"Sec-Fetch-Site": "same-site"}))
        self.assertFalse(self.check("/add?url=x", {"Sec-Fetch-Site": "cross-site"}))
        self.assertFalse(self.check("/add?url=x", {"Sec-Fetch-Site": "same-origin"}))

    def test_extension_requests_pass_sec_fetch_check(self):
        # طلبات الـ background بتوصل بـ Sec-Fetch-Site: none أو من غيره
        self.assertTrue(self.check("/add?url=x", {"Sec-Fetch-Site": "none"}))
        self.assertTrue(self.check("/add?url=x", {"Sec-Fetch-Site": "none",
                                                  "Origin": "chrome-extension://abc"}))

    def test_token_pairs_on_first_use(self):
        """توكن محلي بأول استخدام (3.14.2): أول توكن يتقبل ويتحفظ، وبعد كده
        أي توكن تاني (أو طلب من غيره) بيترفض."""
        ext = {"Origin": "chrome-extension://abc"}
        # لسه ما فيش توكن محفوظ: أي توكن يتقبل ويتحفظ
        self.assertTrue(self.check("/add?url=x", dict(ext, **{"X-MiniIDM-Token": "tok-1"})))
        self.assertEqual(self.fake._api_token, "tok-1")
        # نفس التوكن: مقبول
        self.assertTrue(self.check("/add?url=x", dict(ext, **{"X-MiniIDM-Token": "tok-1"})))
        # توكن تاني: مرفوض
        self.assertFalse(self.check("/add?url=x", dict(ext, **{"X-MiniIDM-Token": "tok-2"})))
        # من غير توكن بعد الربط: مرفوض
        self.assertFalse(self.check("/add?url=x", ext))


class TestAdaptiveConnections(unittest.TestCase):
    """قرار عدد الاتصالات المتكيّف (3.11): نزوّد طالما السرعة بتزيد، ونثبّت
    على أفضل عدد أول ما الزيادة تبطّل تفرق."""

    def new_state(self, start):
        return app._adaptive_new_state(start)

    def step(self, state, conns, speed):
        return app._adaptive_conns_step(state, conns, speed)

    def test_grows_one_connection_at_a_time(self):
        st = self.new_state(4)
        self.assertEqual(self.step(st, 4, 2e6), ("hold", 4))      # خط الأساس
        self.assertEqual(self.step(st, 4, 4e6), ("grow", 5))      # +100% يستاهل
        self.assertEqual(self.step(st, 5, 6e6), ("grow", 6))      # +50% يستاهل
        self.assertEqual(st["probes"], 2)

    def test_settles_on_best_count_when_growth_stops_helping(self):
        st = self.new_state(8)
        self.assertEqual(self.step(st, 8, 3e6), ("hold", 8))       # خط الأساس
        self.assertEqual(self.step(st, 8, 3e6), ("grow", 9))       # بنجرّب زيادة مرة
        self.assertEqual(self.step(st, 9, 3.05e6), ("hold", 9))    # مجابتش فرق — تأكيد
        self.assertEqual(self.step(st, 9, 3e6), ("settle", 8))     # نرجّع لأفضل عدد
        self.assertEqual(st["stop_reason"], "no-gain")
        self.assertTrue(st["settled"])
        # بعد ما اتقرر، مفيش قرارات تانية
        self.assertEqual(self.step(st, 8, 9e6), ("settled", 8))

    def test_stops_at_hard_cap(self):
        st = self.new_state(15)
        self.assertEqual(self.step(st, 15, 1e6), ("hold", 15))
        self.assertEqual(self.step(st, 15, 5e6), ("grow", 16))
        self.assertEqual(self.step(st, 16, 9e6), ("settle", 16))
        self.assertEqual(st["stop_reason"], "cap")
        self.assertEqual(st["best_conns"], 16)

    def test_small_gain_does_not_count_as_improvement(self):
        st = self.new_state(8)
        self.step(st, 8, 4e6)
        # +5% مش فرق يستاهل، بس بنجرّب الزيادة الأولى برضه
        self.assertEqual(self.step(st, 8, 4.2e6), ("grow", 9))
        self.assertEqual(st["best_conns"], 8)

    def test_slow_start_does_not_grow_forever(self):
        """سرعة ثابتة من الأول: بنجرّب زيادة واحدة بس وبعدها بنثبّت."""
        st = self.new_state(4)
        self.step(st, 4, 1e6)
        self.assertEqual(self.step(st, 4, 1e6), ("grow", 5))
        self.assertEqual(self.step(st, 5, 1e6), ("hold", 5))
        action, n = self.step(st, 5, 1e6)
        self.assertEqual((action, n), ("settle", 4))
        self.assertEqual(st["probes"], 1)

    def test_no_speed_no_decision(self):
        st = self.new_state(8)
        self.assertEqual(self.step(st, 8, 0), ("hold", 8))
        self.assertEqual(self.step(st, 8, 0), ("hold", 8))
        self.assertFalse(st["settled"])

    def test_never_grows_past_cap(self):
        st = app._adaptive_new_state(14, 15)
        self.assertEqual(self.step(st, 14, 1e6), ("hold", 14))
        self.assertEqual(self.step(st, 14, 2e6), ("grow", 15))
        self.assertEqual(self.step(st, 15, 3e6), ("settle", 15))
        self.assertLessEqual(st["best_conns"], st["cap"])


class TestAdaptiveNote(unittest.TestCase):
    """الرسالة اللي بتقول للمستخدم إن الحد من ناحية الموقع مش من البرنامج."""

    def note(self, state):
        fake = type("F", (), {
            "_adaptive_note": staticmethod(app.DownloadManagerApp._adaptive_note)})()
        return fake._adaptive_note(state)

    def test_says_site_is_the_limit(self):
        st = app._adaptive_new_state(8)
        st.update({"best_conns": 8, "max_speed": 3.2 * 1048576,
                   "stop_reason": "no-gain", "settled": True})
        txt = self.note(st)
        self.assertIn("3.20 ميجا/ث", txt)
        self.assertIn("8 اتصال", txt)
        self.assertIn("مش هتفيد", txt)

    def test_silent_when_we_stopped_at_our_own_cap(self):
        st = app._adaptive_new_state(16)
        st.update({"stop_reason": "cap", "settled": True, "max_speed": 9e6})
        self.assertEqual(self.note(st), "")

    def test_silent_before_any_decision(self):
        self.assertEqual(self.note(app._adaptive_new_state(8)), "")
        self.assertEqual(self.note(None), "")


class TestAdaptiveGating(unittest.TestCase):
    """التكييف بيتوقف لما القياس مالوش معنى: حد سرعة، ملف صغير، أو اختيار ١٦+."""

    def state(self, speed_limit, total, nparts):
        fake = type("F", (), {"_speed_limit": speed_limit,
                              "_adaptive_state": app.DownloadManagerApp._adaptive_state})()
        return fake._adaptive_state(total, nparts)

    def test_default_user_choice_starts_adaptive(self):
        st = self.state(0, 100 * 1024 * 1024, 8)
        self.assertIsNotNone(st)
        self.assertEqual((st["start"], st["cap"]), (8, 16))

    def test_speed_limit_disables_adaptation(self):
        self.assertIsNone(self.state(2 * 1048576, 100 * 1024 * 1024, 8))

    def test_small_file_disables_adaptation(self):
        self.assertIsNone(self.state(0, 2 * 1024 * 1024, 8))

    def test_user_choice_at_cap_disables_adaptation(self):
        self.assertIsNone(self.state(0, 100 * 1024 * 1024, 16))
        self.assertIsNone(self.state(0, 100 * 1024 * 1024, 32))


if __name__ == "__main__":
    unittest.main()


class TestCategoryFolders(unittest.TestCase):
    """التحميلات بتتنقل لمجلد التصنيف (فيديو/صوت/…) — التحميلات المباشرة
    والفيديوهات بقوا بنفس الطريقة من 3.11.5."""

    def test_category_names(self):
        self.assertEqual(app._category_for("movie.mp4"), "فيديو")
        self.assertEqual(app._category_for("song.MP3"), "صوت")
        self.assertEqual(app._category_for("pack.rar"), "مضغوط")
        self.assertEqual(app._category_for("setup.exe"), "برامج")
        self.assertEqual(app._category_for("book.pdf"), "مستندات")
        self.assertEqual(app._category_for("photo.jpg"), "صور")
        self.assertEqual(app._category_for("weird.xyz"), "ملفات أخرى")

    def test_move_into_category_folder(self):
        import tempfile, shutil
        with tempfile.TemporaryDirectory() as base:
            fake = type("F", (), {"save_path": base, "_sort_on": True,
                                  "_move_to_category": app.DownloadManagerApp._move_to_category})()
            src = os.path.join(base, "clip.mp4")
            with open(src, "wb") as f:
                f.write(b"data")
            moved = fake._move_to_category(src)
            self.assertIsNotNone(moved)
            self.assertEqual(os.path.dirname(moved), os.path.join(base, "فيديو"))
            self.assertTrue(os.path.exists(moved))
            self.assertFalse(os.path.exists(src))

    def test_sort_off_leaves_file_alone(self):
        import tempfile
        with tempfile.TemporaryDirectory() as base:
            fake = type("F", (), {"save_path": base, "_sort_on": False,
                                  "_move_to_category": app.DownloadManagerApp._move_to_category})()
            src = os.path.join(base, "clip.mp4")
            with open(src, "wb") as f:
                f.write(b"data")
            self.assertIsNone(fake._move_to_category(src))
            self.assertTrue(os.path.exists(src))


class TestTranslations(unittest.TestCase):
    """جدول الترجمة (عربي/إنجليزي): أي نص عربي بيوصل للمستخدم لازم يكون له
    مدخل في الجدول، والمفاتيح الغريبة بترجع عربي زي ما هي."""

    @staticmethod
    def _source_path():
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "downloader.py")

    def arabic_strings_in_source(self):
        """كل النصوص العربية المكتوبة في downloader.py (من غير جدول الترجمة نفسه
        ومن غير الـ docstrings والكومنتات)."""
        import ast
        import re
        with open(self._source_path(), encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src)
        skip = set()
        # جدول الترجمة نفسه مستثنى — هو اللي بنقارن بيه
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                    getattr(t, "id", "") == "_AR_EN" for t in node.targets):
                for sub in ast.walk(node):
                    skip.add(id(sub))
        # الـ docstrings مش نصوص واجهة
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                body = node.body
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)):
                    skip.add(id(body[0].value))
        arabic = re.compile(r"[\u0600-\u06FF]")
        found = {}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in skip and arabic.search(node.value)):
                found.setdefault(node.value, node.lineno)
        return found

    def test_every_arabic_string_has_an_entry(self):
        missing = sorted((line, text) for text, line in self.arabic_strings_in_source().items()
                         if text not in app._AR_EN)
        self.assertEqual(missing, [], "نصوص عربية من غير ترجمة: %r" % (missing,))

    def test_table_has_no_unused_keys(self):
        used = set(self.arabic_strings_in_source())
        unused = sorted(k for k in app._AR_EN if k not in used)
        self.assertEqual(unused, [], "مفاتيح في الجدول مش مستخدمة: %r" % (unused,))

    def test_arabic_comes_back_unchanged(self):
        old = app._LANG
        app._LANG = "ar"
        try:
            for key in app._AR_EN:
                self.assertEqual(app._t(key), key)
        finally:
            app._LANG = old

    def test_english_replaces_every_string(self):
        old = app._LANG
        app._LANG = "en"
        try:
            for key, value in app._AR_EN.items():
                self.assertTrue(value, "ترجمة فاضية لـ %r" % (key,))
                self.assertEqual(app._t(key), value)
        finally:
            app._LANG = old

    def test_unknown_key_falls_back_to_the_arabic_original(self):
        old = app._LANG
        try:
            for lang in ("ar", "en"):
                app._LANG = lang
                self.assertEqual(app._t("نص مش موجود في الجدول"),
                                 "نص مش موجود في الجدول")
                self.assertEqual(app._t("not a key"), "not a key")
        finally:
            app._LANG = old

    def test_placeholders_match_between_arabic_and_english(self):
        """نفس الأسماء في القالبين، وإلا الترجمة هترمي KeyError وقت التشغيل."""
        import re
        field = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)")
        for key, value in app._AR_EN.items():
            self.assertEqual(sorted(set(field.findall(key))), sorted(set(field.findall(value))),
                             "مفاتيح القالب مش زي بعض: %r" % (key,))

    def test_lookup_fills_placeholders(self):
        old = app._LANG
        try:
            app._LANG = "ar"
            self.assertEqual(app._t("أقصى سرعة: {mb} ميجا/ث", mb=2), "أقصى سرعة: 2 ميجا/ث")
            self.assertEqual(app._t("عدد أجزاء التحميل: {n}", n=8), "عدد أجزاء التحميل: 8")
            app._LANG = "en"
            self.assertEqual(app._t("أقصى سرعة: {mb} ميجا/ث", mb=2), "Max speed: 2 MB/s")
        finally:
            app._LANG = old

    def test_category_folders_stay_arabic_in_both_languages(self):
        """أسماء مجلدات التصنيف على القرص — ما بتتغيرش مع اللغة."""
        old = app._LANG
        try:
            for lang in ("ar", "en"):
                app._LANG = lang
                self.assertEqual(app._category_for("movie.mp4"), "فيديو")
                self.assertEqual(app._category_for("weird.xyz"), "ملفات أخرى")
        finally:
            app._LANG = old

    def test_direction_helpers(self):
        old = app._LANG
        try:
            app._LANG = "ar"
            self.assertFalse(app._ltr())
            self.assertEqual(app._align(), "right")
            self.assertEqual(app._anchor(), "e")
            app._LANG = "en"
            self.assertTrue(app._ltr())
            self.assertEqual(app._align(), "left")
            self.assertEqual(app._anchor(), "w")
        finally:
            app._LANG = old


class TestLanguageState(unittest.TestCase):
    """اللغة بتتحفظ في نفس ملف الحالة (~/.miniidm_state.json) وترجع منه،
    من غير ما تضيّع باقي الإعدادات اللي في الملف."""

    def test_language_round_trips_through_the_state_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "state.json")
            saved = {"geometry": "700x620", "zoomed": False, "queue_visible": True,
                     "preferred_browser": "chrome", "parts": 8, "speed_limit": 0,
                     "language": "en"}
            self.assertTrue(app._save_state_file(saved, path))
            loaded = app._load_state_file(path)
            self.assertEqual(app._state_language(loaded), "en")
            # باقي الإعدادات ما بتضيعش
            self.assertEqual(loaded["geometry"], "700x620")
            self.assertEqual(loaded["preferred_browser"], "chrome")
            self.assertEqual(loaded["parts"], 8)

    def test_default_is_arabic(self):
        self.assertEqual(app._state_language({}), "ar")
        self.assertEqual(app._state_language({"language": ""}), "ar")
        self.assertEqual(app._state_language({"language": "fr"}), "ar")
        self.assertEqual(app._state_language(None), "ar")

    def test_missing_or_broken_file_reads_as_empty(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            missing = os.path.join(folder, "nope.json")
            self.assertEqual(app._load_state_file(missing), {})
            broken = os.path.join(folder, "broken.json")
            with open(broken, "w", encoding="utf-8") as f:
                f.write("{not json")
            self.assertEqual(app._load_state_file(broken), {})
            self.assertEqual(app._state_language(app._load_state_file(broken)), "ar")

    def test_saved_language_uses_the_state_file(self):
        """نفس اللي بيحصل عند تشغيل البرنامج: اللغة بتتقرأ قبل بناء الواجهة."""
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "state.json")
            original = app._state_file
            app._state_file = lambda: path
            try:
                self.assertEqual(app._saved_language(), "ar")
                app._save_state_file({"language": "en"})
                self.assertEqual(app._saved_language(), "en")
                app._save_state_file({"language": "ar"})
                self.assertEqual(app._saved_language(), "ar")
            finally:
                app._state_file = original


class _FakeRoot:
    """نافذة وهمية: بتسجّل القايمة اللي بتتحط على النافذة من غير ما تفتح أي حاجة."""

    def __init__(self):
        self.menu = None
        self.children = []

    def __getitem__(self, key):
        if key == "menu":
            return self.menu
        raise KeyError(key)

    def config(self, **kw):
        if "menu" in kw:
            self.menu = kw["menu"]

    def winfo_children(self):
        return list(self.children)

    # نفس الواجهة اللي Tk بيوفّرها والبرنامج بيستخدمها
    def iconify(self):
        pass

    def after(self, *a, **k):
        pass

    def after_idle(self, fn, *a):
        fn()


class _FakeMenu:
    """قايمة وهمية بتسجّل العناصر اللي بتتضاف عليها."""

    def __init__(self, *a, **k):
        self.items = []
        self.destroyed = False

    def add_command(self, **kw):
        self.items.append(kw.get("label"))

    def add_cascade(self, **kw):
        self.items.append(kw.get("label"))

    def add_checkbutton(self, **kw):
        self.items.append(kw.get("label"))

    def add_radiobutton(self, **kw):
        self.items.append(kw.get("label"))

    def add_separator(self):
        self.items.append("-")

    def destroy(self):
        self.destroyed = True


class TestLanguageSwitch(unittest.TestCase):
    """تغيير اللغة بيعيد بناء الواجهة في نفس العملية: القايمة بتتبني باللغة
    الجديدة والطابور والإعدادات بيفضلوا زي ما هم."""

    def build_app(self):
        import threading
        a = object.__new__(app.DownloadManagerApp)
        a.root = _FakeRoot()
        a._speed_limit = 0
        a._sort_on = True
        a._clip_on = False
        a._status_text = "جاهز للتحميل"
        a._progress_value = 0.0
        a.queue_visible = True
        a.save_path = "/tmp/downloads"
        a._parts_value = 8
        a._active_job = None
        a.available_qualities = {"فيديو - 720p — ≈ 5 ميجا": "best[height<=720]"}
        a._qualities_url = "https://example.com/v"
        a._quality_dialog_open = False
        a.jobs = [{"id": 1, "title": "a.mp4", "status": "waiting", "removed": False,
                   "status_tpl": "في الانتظار", "status_args": {}, "progress": 0.0}]
        a._queue_lock = threading.Lock()
        a._ui_refresh_pending = False
        a.status_label = types.SimpleNamespace(config=lambda **k: None)
        a.progress_bar = types.SimpleNamespace(config=lambda **k: None)
        a.saved = []
        a._save_window_state = lambda: a.saved.append({"lang": app._LANG})
        return a

    def test_switch_rebuilds_the_menu_and_keeps_the_queue(self):
        old_lang, old_menu = app._LANG, app.tk.Menu
        app._LANG = "ar"
        app.tk.Menu = _FakeMenu
        try:
            a = self.build_app()
            a._build_ui()
            self.assertEqual(a.root.menu.items[0], "الملف")
            self.assertEqual(a.root.menu.items[1], "English")

            a._switch_language()

            self.assertEqual(app._LANG, "en")
            self.assertEqual(a.saved, [{"lang": "en"}])        # اللغة اتحفظت
            self.assertEqual(a.root.menu.items[0], "File")      # الواجهة بقت إنجليزي
            self.assertEqual(a.root.menu.items[1], "العربية")
            self.assertEqual(len(a.jobs), 1)                    # الطابور ما ضاعش
            self.assertEqual(a.available_qualities, {})         # الجودات القديمة اتشالت
            self.assertFalse(a._clip_on)                        # الإعدادات زي ما هي
            self.assertEqual(a._parts_value, 8)

            a._switch_language()

            self.assertEqual(app._LANG, "ar")
            self.assertEqual(a.root.menu.items[0], "الملف")
            self.assertEqual(len(a.jobs), 1)
        finally:
            app._LANG = old_lang
            app.tk.Menu = old_menu

    def test_queue_status_renders_in_the_current_language(self):
        old_lang = app._LANG
        try:
            a = self.build_app()
            app._LANG = "ar"
            self.assertEqual(a._job_status_text(a.jobs[0]), "في الانتظار")
            app._LANG = "en"
            self.assertEqual(a._job_status_text(a.jobs[0]), "Waiting")
            a._set_job_status(a.jobs[0], "فشل ❌: {err}", err="timeout")
            self.assertEqual(a._job_status_text(a.jobs[0]), "Failed ❌: timeout")
            # نص تقدم جاهز بأرقام بيلغي القالب الثابت
            a._set_job_progress(a.jobs[0], "Downloading 5%", 5)
            self.assertEqual(a._job_status_text(a.jobs[0]), "Downloading 5%")
        finally:
            app._LANG = old_lang


class _FakeApp:
    """نسخة بسيطة من البرنامج للاختبار من غير واجهة (مش محتاجين Tk)."""

    def __init__(self, save_path, parts=4, speed_limit=0):
        import threading
        self.save_path = save_path
        self._rate_hits = []
        self._rate_lock = threading.Lock()
        self.jobs = []
        self._sort_on = True
        self._speed_limit = speed_limit
        self._parts_value = parts
        self._preferred_browser = None
        self._merging = False
        self._log = []

    EXTENSION_PORT = app.DownloadManagerApp.EXTENSION_PORT
    PARTS_CHOICES = app.DownloadManagerApp.PARTS_CHOICES
    DIRECT_EXTS = app.DownloadManagerApp.DIRECT_EXTS
    _parts_count = app.DownloadManagerApp._parts_count
    _safe_filename = app.DownloadManagerApp._safe_filename
    _url_is_internal = staticmethod(app.DownloadManagerApp._url_is_internal)
    _set_job_status = lambda self, job, text, **kw: job.__setitem__("status_text", text)

    def __getattr__(self, name):
        """أي دالة تانية في البرنامج بنستخدمها زي ما هي (من غير Tk)."""
        fn = getattr(app.DownloadManagerApp, name, None)
        if callable(fn):
            return fn.__get__(self, type(self))
        raise AttributeError(name)
    _log_error = lambda self, m: self._log.append(str(m))
    _set_job_progress = lambda self, job, text, pct: (job.__setitem__("status_text", text),
                                                     job.__setitem__("progress", pct))
    _report_progress = lambda self, job, done, total, prefix="": None
    _throttle = lambda self, *a, **k: None
    _merge_status_loop = lambda self, job: None
    _head_or_probe = app.DownloadManagerApp._head_or_probe
    _direct_filename = app.DownloadManagerApp._direct_filename
    _junk_name = app.DownloadManagerApp._junk_name
    _looks_binary = app.DownloadManagerApp._looks_binary
    _resolve_from_html = app.DownloadManagerApp._resolve_from_html
    _move_to_category = app.DownloadManagerApp._move_to_category
    _finish_part_file = app.DownloadManagerApp._finish_part_file
    _download_single_part = app.DownloadManagerApp._download_single_part
    _download_multi_part = app.DownloadManagerApp._download_multi_part
    _download_direct_file = app.DownloadManagerApp._download_direct_file


def _new_job(url):
    import threading
    return {"url": url, "headers": {}, "pause_event": threading.Event(),
            "progress": 0.0, "status_text": "", "removed": False,
            "attempts": 0, "title": "", "speed": 0.0, "_conn_note": ""}


class TestDirectDownloadRules(unittest.TestCase):
    """قواعد اتأكدت من تجربة حقيقية على لينكس (3.12.1)."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="miniidm-test-")
        self.fake = _FakeApp(self.tmp)
        # الاختبارات دي بتشتغل على سيرفر محلي (127.0.0.1)، والبرنامج بيرفض
        # العناوين الداخلية في الوضع العادي. حماية العناوين متغطية في TestSecurity
        # وفي اختبارات التحويلات/التثبيت تحت.
        self.fake._url_is_internal = lambda url: False
        self.fake._ip_is_internal = lambda ip: False

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _serve(self, body, ctype="application/octet-stream", fake_len=None,
               ranges=False, path_filter=None):
        """سيرفر محلي صغير بيرجّع الرد اللي عايزينه."""
        import http.server, threading
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(fake_len if fake_len is not None else len(body)))
                if ranges:
                    self.send_header("Accept-Ranges", "bytes")
                self.end_headers()

            def do_GET(self):
                rng = self.headers.get("Range")
                if rng and ranges:
                    start = int(rng.split("=")[1].split("-")[0])
                    chunk = body[start:]
                    self.send_response(206)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Range",
                                     "bytes %d-%d/%d" % (start, len(body) - 1, len(body)))
                    self.send_header("Content-Length", str(len(chunk)))
                    self.end_headers()
                    self.wfile.write(chunk)
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                if ranges:
                    self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return "http://127.0.0.1:%d/file.bin" % srv.server_address[1]

    def test_server_lying_about_length_still_completes(self):
        # raw.githubusercontent: HEAD بيعلن 2063 والملف الحقيقي أكبر — لازم يكتمل
        body = b"x" * 5000
        url = self._serve(body, fake_len=2063)
        job = _new_job(url)
        self.fake._download_direct_file(job)
        import os
        got = []
        for root, _d, fs in os.walk(self.tmp):
            for fn in fs:
                got.append(os.path.join(root, fn))
        self.assertEqual(len(got), 1)
        self.assertEqual(os.path.getsize(got[0]), 5000)

    def test_truncated_download_still_fails(self):
        # لو السيرفر قال 5000 وبعت أقل، لازم يفشل مش يعدّي
        import http.server, threading
        body = b"y" * 100

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", "5000")
                self.end_headers()

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", "5000")
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        job = _new_job("http://127.0.0.1:%d/file.bin" % srv.server_address[1])
        with self.assertRaises(Exception):
            self.fake._download_direct_file(job)

    def test_html_page_without_extension_is_refused(self):
        # ويكيبيديا: /wiki/مصر بيرجّع HTML من غير امتداد — كان بيتحمل كـ .bin
        url = self._serve("<html><body>article</body></html>", ctype="text/html")
        job = _new_job(url.replace("/file.bin", "/wiki/page"))
        with self.assertRaises(RuntimeError) as ctx:
            self.fake._download_direct_file(job)
        self.assertIn("صفحة ويب", str(ctx.exception))

    def test_resolve_from_html_skips_icons(self):
        from unittest import mock
        html = '<html><head><link href="/assets/fluidicon.png"></head><body>no files</body></html>'
        r = mock.Mock()
        r.text = html
        r.url = "https://example.com/page"
        r.status_code = 200
        with mock.patch.object(app.requests.Session, "request", return_value=r):
            self.assertIsNone(self.fake._resolve_from_html("https://example.com/page"))

    def test_resolve_from_html_refuses_ambiguous_pages(self):
        from unittest import mock
        html = ('<a href="/a/movie1.mp4">1</a><a href="/b/movie2.mp4">2</a>')
        r = mock.Mock()
        r.text = html
        r.url = "https://example.com/page"
        r.status_code = 200
        with mock.patch.object(app.requests.Session, "request", return_value=r):
            self.assertIsNone(self.fake._resolve_from_html("https://example.com/page"))

    def test_resolve_from_html_picks_the_only_file(self):
        from unittest import mock
        html = '<a href="/assets/logo.png">x</a><a href="/files/movie.mp4">download</a>'
        r = mock.Mock()
        r.text = html
        r.url = "https://example.com/page"
        r.status_code = 200
        with mock.patch.object(app.requests.Session, "request", return_value=r):
            got = self.fake._resolve_from_html("https://example.com/page")
        self.assertEqual(got, "https://example.com/files/movie.mp4")


class TestResilience(unittest.TestCase):
    """التحسينات: إعادة المحاولة، الرجوع لاتصال واحد، وتشخيص الرفض."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="miniidm-res-")
        self.fake = _FakeApp(self.tmp)
        # نفس سبب TestDirectDownloadRules: سيرفر محلي، وفحص الشبكة الداخلية
        # متغطي في مكانه.
        self.fake._url_is_internal = lambda url: False
        self.fake._ip_is_internal = lambda ip: False

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _files(self):
        import os
        out = []
        for root, _d, fs in os.walk(self.tmp):
            for fn in fs:
                if not fn.endswith((".part", ".json")):
                    out.append(os.path.join(root, fn))
        return out

    def _serve(self, handler_cls):
        import http.server, threading
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return "http://127.0.0.1:%d/f.bin" % srv.server_address[1]

    def test_single_part_retries_after_dropped_connection(self):
        import http.server
        body = b"z" * 400000
        state = {"hits": 0}

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()

            def do_GET(self):
                rng = self.headers.get("Range")
                if rng == "bytes=0-0":
                    self.send_response(206)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Range", "bytes 0-0/%d" % len(body))
                    self.send_header("Content-Length", "1")
                    self.end_headers()
                    self.wfile.write(body[:1])
                    return
                state["hits"] += 1
                if state["hits"] == 1:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body[:150000])
                    self.wfile.flush()
                    self.close_connection = True
                    try:
                        self.connection.close()
                    except Exception:
                        pass
                    return
                if rng:
                    start = int(rng.split("=")[1].split("-")[0])
                    chunk = body[start:]
                    self.send_response(206)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Range",
                                     "bytes %d-%d/%d" % (start, len(body) - 1, len(body)))
                    self.send_header("Content-Length", str(len(chunk)))
                    self.end_headers()
                    self.wfile.write(chunk)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        url = self._serve(H)
        job = _new_job(url)
        self.fake._download_direct_file(job)
        files = self._files()
        self.assertEqual(len(files), 1)
        self.assertEqual(os.path.getsize(files[0]), len(body))
        self.assertGreaterEqual(state["hits"], 2)

    def test_multi_part_survives_one_dropped_connection(self):
        import http.server
        body = b"q" * (3 * 1024 * 1024)
        state = {"gets": 0}

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()

            def do_GET(self):
                rng = self.headers.get("Range")
                if rng == "bytes=0-0":
                    self.send_response(206)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Range", "bytes 0-0/%d" % len(body))
                    self.send_header("Content-Length", "1")
                    self.end_headers()
                    self.wfile.write(body[:1])
                    return
                state["gets"] += 1
                if state["gets"] == 1:
                    # نبدأ نرد بالجزء المطلوب ونقطع في النص
                    a, b = rng.split("=")[1].split("-")
                    start = int(a)
                    end = int(b) if b else len(body) - 1
                    self.send_response(206)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Range",
                                     "bytes %d-%d/%d" % (start, end, len(body)))
                    self.send_header("Content-Length", str(end - start + 1))
                    self.end_headers()
                    self.wfile.write(body[start:start + 1000])
                    self.wfile.flush()
                    self.close_connection = True
                    try:
                        self.connection.close()
                    except Exception:
                        pass
                    return
                start, end = 0, len(body) - 1
                if rng:
                    spec = rng.split("=")[1]
                    a, b = spec.split("-")
                    start = int(a)
                    end = int(b) if b else len(body) - 1
                chunk = body[start:end + 1]
                self.send_response(206)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Range",
                                 "bytes %d-%d/%d" % (start, end, len(body)))
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)

        url = self._serve(H)
        job = _new_job(url)
        self.fake._download_direct_file(job)
        files = self._files()
        self.assertEqual(len(files), 1)
        self.assertEqual(os.path.getsize(files[0]), len(body))
        # الاتصال اللي قطع اتعامل معاه كإعادة محاولة، مش كفشل للتحميل كله
        self.assertIsNone(job.get("_multi_error"))

    def test_403_names_the_site_and_the_reason(self):
        import http.server

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()

        url = self._serve(H)
        job = _new_job(url)
        with self.assertRaises(RuntimeError) as ctx:
            self.fake._download_direct_file(job)
        msg = str(ctx.exception)
        self.assertIn("403", msg)
        self.assertIn("127.0.0.1", msg)
        self.assertIn("رافض", msg)

    def test_cloudflare_page_explains_the_block(self):
        import http.server

        page = ("<html><head><title>Just a moment...</title></head>"
                "<body>Checking your browser before accessing. "
                "Enable JavaScript and cookies to continue.</body></html>").encode()

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

        url = self._serve(H)
        job = _new_job(url.replace("/f.bin", "/watch/movie"))
        with self.assertRaises(RuntimeError) as ctx:
            self.fake._download_direct_file(job)
        self.assertIn("Cloudflare", str(ctx.exception))


class _FakeHandler:
    """بديل لمعالج HTTP: الهيدرز بس اللي يهمنا في فحص الأمان."""

    def __init__(self, headers):
        self.headers = headers


class TestSecurity(unittest.TestCase):
    """تأمين السيرفر المحلي: Host، الشبكة الداخلية، حد المعدّل، أسماء الملفات."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="miniidm-sec-")
        self.fake = _FakeApp(self.tmp)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_host_header_must_be_local(self):
        ok = self.fake._api_auth_ok
        self.assertTrue(ok(_FakeHandler({"Host": "127.0.0.1:8765",
                                         "Origin": "chrome-extension://abcdefghijklmnop"})))
        self.assertTrue(ok(_FakeHandler({"Host": "localhost:8765",
                                         "Origin": "chrome-extension://abcdefghijklmnop"})))
        # DNS rebinding: دومين بيوجّه لـ 127.0.0.1
        self.assertFalse(ok(_FakeHandler({"Host": "evil.example:8765",
                                          "Origin": "chrome-extension://abcdefghijklmnop"})))

    def test_web_page_origin_is_rejected(self):
        ok = self.fake._api_auth_ok
        self.assertFalse(ok(_FakeHandler({"Host": "127.0.0.1:8765",
                                          "Origin": "https://evil.example"})))
        self.assertFalse(ok(_FakeHandler({"Host": "127.0.0.1:8765",
                                          "Sec-Fetch-Site": "cross-site"})))
        self.assertFalse(ok(_FakeHandler({"Host": "127.0.0.1:8765",
                                          "Origin": "null"})))

    def test_internal_network_urls_are_refused(self):
        for u in ("http://127.0.0.1:8080/x", "http://localhost/x",
                  "http://192.168.1.1/x", "http://10.1.2.3/x",
                  "http://172.16.5.5/x", "http://169.254.169.254/latest/meta-data",
                  "http://[::1]/x"):
            self.assertTrue(self.fake._url_is_internal(u), u)
        for u in ("http://93.184.216.34/x", "https://example.com/movie.mp4"):
            self.assertFalse(self.fake._url_is_internal(u), u)

    def test_extension_add_refuses_internal_url(self):
        self.fake.jobs = []
        import threading
        self.fake._queue_lock = threading.Lock()
        ok, msg = self.fake._extension_add_url("http://192.168.1.1/admin")
        self.assertFalse(ok)
        self.assertIn("الشبكة الداخلية", msg)

    def test_rate_limit_caps_requests(self):
        allowed = [self.fake._rate_ok() for _ in range(45)]
        self.assertEqual(sum(1 for a in allowed if a), 40)
        self.assertFalse(allowed[-1])

    def test_filename_cannot_escape_download_folder(self):
        f = self.fake._safe_filename
        for bad in ("../../etc/passwd", "..\\..\\windows\\system32\\x.dll",
                    "/etc/passwd", "C:\\Windows\\x.exe", "..", "  ..  "):
            name = f(bad)
            self.assertNotIn("/", name)
            self.assertNotIn("\\", name)
            self.assertNotIn(":", name)
            self.assertFalse(name.startswith("."))
        self.assertEqual(f("movie.mkv"), "movie.mkv")


class TestArabicShaping(unittest.TestCase):
    """لينكس: Tk مش بيشكّل العربي، فبنشكّله قبل الرسم (3.14.1)."""

    def setUp(self):
        self._old_active = app._SHAPING_ACTIVE
        self._old_lang = app._LANG

    def tearDown(self):
        app._SHAPING_ACTIVE = self._old_active
        app._LANG = self._old_lang

    def test_latin_text_is_untouched(self):
        app._SHAPING_ACTIVE = True
        self.assertEqual(app._shape_arabic("Mini IDM 3.14"), "Mini IDM 3.14")
        self.assertEqual(app._shape_arabic(""), "")

    def test_arabic_is_shaped_when_active(self):
        if not app._enable_arabic_shaping():
            self.skipTest("arabic-reshaper/python-bidi مش متثبتين")
        out = app._shape_arabic("صباح الخير")
        self.assertNotEqual(out, "صباح الخير")       # اتحوّل لشكل بصري
        self.assertEqual(len(out), len("صباح الخير"))  # نفس عدد الحروف
        self.assertTrue(any("\uFE70" <= ch <= "\uFEFF" for ch in out),
                        "المفروض يطلع حروف presentation forms")

    def test_raw_strings_are_not_shaped(self):
        if not app._enable_arabic_shaping():
            self.skipTest("arabic-reshaper/python-bidi مش متثبتين")
        app._LANG = "ar"
        ui = app._t("رابط غير صالح")
        wire = app._t("رابط غير صالح", raw=True)
        self.assertNotEqual(ui, wire)                 # الواجهة متشكّلة
        self.assertEqual(wire, "رابط غير صالح")        # JSON سليم
