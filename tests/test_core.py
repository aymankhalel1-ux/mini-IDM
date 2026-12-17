"""اختبارات أساسية لـ Mini IDM — تشتغل من غير فتح الواجهة.

    python -m unittest discover -s tests -v
"""
import os
import sys
import types
import unittest

# --- tkinter مش موجود على سيرفرات لينكس فاضية: نعمل بديل بسيط عشان الاستيراد ينجح ---
try:
    import tkinter  # noqa: F401
except Exception:  # pragma: no cover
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
        mod = types.ModuleType("tkinter." + sub)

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
        self.fake = type("F", (), {"_api_auth_ok": app.DownloadManagerApp._api_auth_ok})()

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

    def test_token_no_longer_required(self):
        # وجود توكن أو غيابه ما بيفرقش خلاص — الشرط الوحيد هو الـ Origin
        self.assertTrue(self.check("/add?url=x", {"Origin": "chrome-extension://abc",
                                                  "X-MiniIDM-Token": "whatever"}))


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
