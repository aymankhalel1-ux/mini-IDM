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
    class Handler:
        def __init__(self, path, headers):
            self.path = path
            self.headers = headers

    def setUp(self):
        self.fake = type("F", (), {"_api_auth_ok": app.DownloadManagerApp._api_auth_ok,
                                   "api_token": "A1B2C3D4"})()

    def check(self, path, headers):
        return self.fake._api_auth_ok(self.Handler(path, headers))

    def test_token_accepted(self):
        self.assertTrue(self.check("/add?url=x", {"X-MiniIDM-Token": "A1B2C3D4"}))
        self.assertTrue(self.check("/add?url=x", {"X-MiniIDM-Token": "a1b2c3d4"}))
        self.assertTrue(self.check("/add?url=x&token=A1B2C3D4", {}))

    def test_missing_or_wrong_token_rejected(self):
        self.assertFalse(self.check("/add?url=x", {}))
        self.assertFalse(self.check("/add?url=x", {"X-MiniIDM-Token": "ZZZZ"}))

    def test_foreign_origin_rejected(self):
        self.assertFalse(self.check("/add?url=x", {"X-MiniIDM-Token": "A1B2C3D4",
                                                   "Origin": "https://evil.example"}))
        self.assertFalse(self.check("/add?url=x", {"X-MiniIDM-Token": "A1B2C3D4",
                                                   "Origin": "null"}))
        self.assertTrue(self.check("/add?url=x", {"X-MiniIDM-Token": "A1B2C3D4",
                                                  "Origin": "chrome-extension://abc"}))


if __name__ == "__main__":
    unittest.main()
