"""اختبارات تحديث yt-dlp التلقائي (3.14.3).

بتشتغل من غير شبكة: الـHTTP والـwheel بيتعملوا محليًا.
"""
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from test_core import app
except ImportError:                                    # python -m unittest tests.*
    from tests.test_core import app


class _Resp:
    def __init__(self, content=b"", status=200, chunks=None):
        self.content = content
        self.status_code = status
        self._chunks = chunks
        self.closed = False

    def iter_content(self, chunk_size=65536):
        for c in (self._chunks or []):
            yield c

    def close(self):
        self.closed = True


def _wheel_bytes(files):
    """بيبني wheel وهمي (zip) فيه الملفات المطلوبة."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


PYPI_JSON = json.dumps({
    "info": {"version": "2026.11.18"},
    "urls": [
        {"filename": "yt_dlp-2026.11.18.tar.gz", "url": "https://example.com/x.tar.gz"},
        {"filename": "yt_dlp-2026.11.18-py3-none-any.whl",
         "url": "https://files.example.com/yt_dlp-2026.11.18-py3-none-any.whl"},
    ],
}).encode()


class TestVersionCompare(unittest.TestCase):
    def test_version_tuple(self):
        self.assertEqual(app._version_tuple("2026.10.21"), (2026, 10, 21))
        self.assertEqual(app._version_tuple("v2026.1.5"), (2026, 1, 5))
        self.assertEqual(app._version_tuple(""), (0,))
        self.assertEqual(app._version_tuple(None), (0,))

    def test_needs_update(self):
        self.assertTrue(app._needs_update("2026.01.01", "2026.10.21"))
        self.assertTrue(app._needs_update("2025.12.31", "2026.01.01"))
        self.assertFalse(app._needs_update("2026.10.21", "2026.10.21"))
        self.assertFalse(app._needs_update("2026.11.01", "2026.10.21"))
        # إصدار جديد مش معروف: ما نعملش تحديث على العمي
        self.assertFalse(app._needs_update("2026.10.21", ""))
        self.assertFalse(app._needs_update("2026.10.21", None))


class TestReleaseInfo(unittest.TestCase):
    def test_reads_pypi(self):
        info = app._ytdlp_release_info(http=lambda url: _Resp(PYPI_JSON))
        self.assertEqual(info["version"], "2026.11.18")
        self.assertIn("py3-none-any.whl", info["wheel_url"])
        self.assertEqual(info["source"], "pypi")

    def test_falls_back_to_github(self):
        gh = json.dumps({"tag_name": "v2026.11.18",
                         "assets": [{"name": "yt_dlp-2026.11.18-py3-none-any.whl",
                                     "browser_download_url": "https://gh.example.com/w.whl"}]}).encode()

        def http(url):
            if "pypi" in url:
                raise OSError("blocked")
            return _Resp(gh)

        info = app._ytdlp_release_info(http=http)
        self.assertEqual(info["version"], "2026.11.18")
        self.assertEqual(info["source"], "github")
        self.assertTrue(info["wheel_url"].endswith(".whl"))

    def test_network_down_is_silent(self):
        def http(url):
            raise OSError("no network")

        self.assertEqual(app._ytdlp_release_info(http=http), {})


class TestDownloadWheel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-dl-")
        self.dest = os.path.join(self.tmp, "yt.whl")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_downloads(self):
        ok, why = app._download_ytdlp_wheel(
            "https://x/y.whl", self.dest,
            http=lambda url: _Resp(chunks=[b"abc", b"def"]))
        self.assertTrue(ok, why)
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), b"abcdef")

    def test_http_error(self):
        ok, why = app._download_ytdlp_wheel("https://x/y.whl", self.dest,
                                            http=lambda url: _Resp(status=404))
        self.assertFalse(ok)
        self.assertEqual(why, "http")

    def test_network_error(self):
        def boom(url):
            raise OSError("reset")

        ok, why = app._download_ytdlp_wheel("https://x/y.whl", self.dest, http=boom)
        self.assertFalse(ok)
        self.assertEqual(why, "network")

    def test_no_link(self):
        ok, why = app._download_ytdlp_wheel("", self.dest)
        self.assertFalse(ok)
        self.assertEqual(why, "nolink")


class TestInstallWheel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-inst-")
        self.target = os.path.join(self.tmp, "ytdlp")

    def tearDown(self):
        for root, dirs, files in os.walk(self.tmp):
            for d in dirs:
                try:
                    os.chmod(os.path.join(root, d), 0o755)
                except OSError:
                    pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_wheel(self, name="w.whl", files=None):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as f:
            f.write(_wheel_bytes(files or {
                "yt_dlp/__init__.py": "from yt_dlp.version import __version__\n",
                "yt_dlp/version.py": "__version__ = '2026.11.18'\n",
                "yt_dlp-2026.11.18.dist-info/METADATA": "Name: yt-dlp\n",
            }))
        return path

    def test_installs_the_package(self):
        ok, why = app._install_ytdlp_wheel(self._write_wheel(), self.target)
        self.assertTrue(ok, why)
        pkg = os.path.join(self.target, "yt_dlp")
        self.assertTrue(os.path.isfile(os.path.join(pkg, "__init__.py")))
        self.assertTrue(os.path.isfile(os.path.join(pkg, "version.py")))
        # ملفات الـdist-info مش بتتنسخ
        self.assertFalse(any(n.endswith("dist-info") for n in os.listdir(self.target)))
        # مفيش نسخة قديمة سايبة
        self.assertFalse(os.path.exists(pkg + ".old"))

    def test_reinstall_replaces_the_old_copy(self):
        ok, _ = app._install_ytdlp_wheel(self._write_wheel("a.whl"), self.target)
        self.assertTrue(ok)
        old = os.path.join(self.target, "yt_dlp", "old_file.py")
        with open(old, "w") as f:
            f.write("x")
        ok, _ = app._install_ytdlp_wheel(
            self._write_wheel("b.whl", {"yt_dlp/__init__.py": "y = 2\n"}), self.target)
        self.assertTrue(ok)
        self.assertFalse(os.path.exists(old))      # النسخة الجديدة حلت محل القديمة
        self.assertTrue(os.path.isfile(os.path.join(self.target, "yt_dlp", "__init__.py")))

    def test_wheel_without_the_package(self):
        ok, why = app._install_ytdlp_wheel(
            self._write_wheel(files={"other/__init__.py": "x"}), self.target)
        self.assertFalse(ok)
        self.assertEqual(why, "nopkg")

    def test_corrupt_file(self):
        path = os.path.join(self.tmp, "bad.whl")
        with open(path, "wb") as f:
            f.write(b"not a zip")
        ok, why = app._install_ytdlp_wheel(path, self.target)
        self.assertFalse(ok)
        self.assertEqual(why, "corrupt")

    def test_zip_slip_is_ignored(self):
        path = self._write_wheel(files={
            "yt_dlp/__init__.py": "x = 1\n",
            "yt_dlp/../../evil.txt": "pwned",
        })
        ok, why = app._install_ytdlp_wheel(path, self.target)
        self.assertTrue(ok, why)
        # مفيش ملف اتكتب برّه مجلد التحديث
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.txt")))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.tmp), "evil.txt")))

    def test_permission_denied(self):
        ro = os.path.join(self.tmp, "ro")
        os.makedirs(ro)
        os.chmod(ro, stat.S_IRUSR | stat.S_IXUSR)      # قراءة وتنفيذ بس
        if os.access(ro, os.W_OK):
            self.skipTest("بنشتغل كـroot — الصلاحيات مش بتتفرض")
        ok, why = app._install_ytdlp_wheel(self._write_wheel(), os.path.join(ro, "ytdlp"))
        self.assertFalse(ok)
        self.assertEqual(why, "permission")


class TestPythonRequirement(unittest.TestCase):
    def test_satisfied(self):
        self.assertTrue(app._python_satisfies(""))
        self.assertTrue(app._python_satisfies(None))
        self.assertTrue(app._python_satisfies(">=3.8"))
        self.assertTrue(app._python_satisfies(">=3.10, <4"))
        self.assertTrue(app._python_satisfies(">=3.9.1"))

    def test_not_satisfied(self):
        self.assertFalse(app._python_satisfies(">=3.11"))
        self.assertFalse(app._python_satisfies(">=3.11, <4"))
        self.assertFalse(app._python_satisfies(">3.10.99"))

    def test_garbage_is_treated_as_ok(self):
        self.assertTrue(app._python_satisfies("من غير شرط معروف"))


class TestIncompatiblePackage(unittest.TestCase):
    """نسخة جديدة مش بتتحمّل: ما بتحلّش محل الشغالة."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-bad-")
        self.target = os.path.join(self.tmp, "ytdlp")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_broken_package_is_refused(self):
        path = os.path.join(self.tmp, "bad.whl")
        with open(path, "wb") as f:
            f.write(_wheel_bytes({
                "yt_dlp/__init__.py": "raise ImportError('needs a newer python')\n",
            }))
        ok, why = app._install_ytdlp_wheel(path, self.target)
        self.assertFalse(ok)
        self.assertEqual(why, "incompatible")
        self.assertFalse(os.path.isdir(os.path.join(self.target, "yt_dlp")))


class TestUpdatedLoader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-load-")
        self._old = app._ytdlp_update_dir
        app._ytdlp_update_dir = lambda: self.tmp

    def tearDown(self):
        app._ytdlp_update_dir = self._old
        sys.modules.pop("_miniidm_test_pkg", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_update_means_none(self):
        self.assertIsNone(app._load_updated_ytdlp())

    def test_loads_the_updated_package(self):
        pkg = os.path.join(self.tmp, "yt_dlp")
        os.makedirs(pkg)
        with open(os.path.join(pkg, "__init__.py"), "w") as f:
            f.write("__version__ = '2026.11.18'\n")
        mod = app._load_updated_ytdlp()
        self.assertIsNotNone(mod)
        self.assertEqual(mod.__version__, "2026.11.18")

    def test_broken_update_is_ignored(self):
        pkg = os.path.join(self.tmp, "yt_dlp")
        os.makedirs(pkg)
        with open(os.path.join(pkg, "__init__.py"), "w") as f:
            f.write("raise ImportError('broken')\n")
        self.assertIsNone(app._load_updated_ytdlp())

    def test_marker_roundtrip(self):
        self.assertTrue(app._write_ytdlp_marker("2026.11.18"))
        data = app._read_ytdlp_marker()
        self.assertEqual(data.get("version"), "2026.11.18")


class _FakeRoot:
    """جذر واجهة وهمي: بينفّذ أي دالة بتتجدول على طول."""

    def after(self, ms, fn=None, *a):
        if callable(fn):
            fn()
        return "id"


class _UpdApp:
    """بديل صغير للبرنامج: بيسجّل رسائل الحالة بدل الواجهة."""

    YTDLP_REASONS = app.DownloadManagerApp.YTDLP_REASONS
    _ytdlp_reason_text = app.DownloadManagerApp._ytdlp_reason_text
    _ytdlp_status = lambda self, text: self.statuses.append(text)
    _ytdlp_warn_once = app.DownloadManagerApp._ytdlp_warn_once
    _ytdlp_update_worker = app.DownloadManagerApp._ytdlp_update_worker
    _maybe_update_ytdlp_async = app.DownloadManagerApp._maybe_update_ytdlp_async
    _save_window_state = lambda self: True
    _log_error = lambda self, text: self.errors.append(text)

    def __init__(self):
        self.statuses = []
        self.warnings = []
        self.errors = []
        self.root = _FakeRoot()
        self._active_job = None
        self._ytdlp_checked_at = 0.0
        self._ytdlp_updating = False
        self.YTDLP_IDLE_WAIT = 0


class TestUpdateWorker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-wrk-")
        self._old_dir = app._ytdlp_update_dir
        app._ytdlp_update_dir = lambda: self.tmp
        self._old_rel = app._ytdlp_release_info
        self._old_cur = app._ytdlp_current_version
        self._old_dl = app._download_ytdlp_wheel
        app._ytdlp_current_version = lambda: "2026.10.21"
        self.app = _UpdApp()
        self.wheel = os.path.join(self.tmp, "w.whl")
        with open(self.wheel, "wb") as f:
            f.write(_wheel_bytes({"yt_dlp/__init__.py": "x = 1\n", "yt_dlp/version.py": "__version__ = '2026.11.18'\n"}))

    def tearDown(self):
        app._ytdlp_update_dir = self._old_dir
        app._ytdlp_release_info = self._old_rel
        app._ytdlp_current_version = self._old_cur
        app._download_ytdlp_wheel = self._old_dl
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_does_not_run_during_a_download(self):
        self.app._active_job = {"id": 1}
        called = {"n": 0}

        def info(**kw):
            called["n"] += 1
            return {"version": "2026.11.18", "wheel_url": "https://x/w.whl"}

        app._ytdlp_release_info = info
        self.app._ytdlp_update_worker(force=True)
        self.assertEqual(called["n"], 0)          # ما لمسش الشبكة أصلاً
        self.assertEqual(self.app.statuses, [])

    def test_updates_when_newer(self):
        app._ytdlp_release_info = lambda **kw: {"version": "2026.11.18",
                                                "wheel_url": "https://x/w.whl"}

        def fake_download(url, dest, **kw):
            shutil.copyfile(self.wheel, dest)
            return True, ""

        app._download_ytdlp_wheel = fake_download
        self.app._ytdlp_update_worker(force=True)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "yt_dlp", "__init__.py")))
        self.assertEqual(app._read_ytdlp_marker().get("version"), "2026.11.18")
        self.assertTrue(any("2026.11.18" in s for s in self.app.statuses))

    def test_does_nothing_when_already_current(self):
        app._ytdlp_release_info = lambda **kw: {"version": "2026.10.21",
                                                "wheel_url": "https://x/w.whl"}
        self.app._ytdlp_update_worker(force=True)
        self.assertFalse(os.path.isdir(os.path.join(self.tmp, "yt_dlp")))
        self.assertEqual(self.app.statuses, [])

    def test_download_failure_keeps_the_old_version(self):
        app._ytdlp_release_info = lambda **kw: {"version": "2026.11.18",
                                                "wheel_url": "https://x/w.whl"}
        app._download_ytdlp_wheel = lambda url, dest, **kw: (False, "network")
        self.app._ytdlp_update_worker(force=True)
        self.assertFalse(os.path.isdir(os.path.join(self.tmp, "yt_dlp")))
        self.assertTrue(any("yt-dlp" in s for s in self.app.statuses))

    def test_permission_failure_warns_once(self):
        from unittest import mock
        shown = []
        self._mb = mock.patch.object(app.messagebox, "showwarning",
                                     side_effect=lambda *a, **k: shown.append(a))
        self._mb.start()
        self.addCleanup(self._mb.stop)
        app._ytdlp_release_info = lambda **kw: {"version": "2026.11.18",
                                                "wheel_url": "https://x/w.whl"}
        app._download_ytdlp_wheel = lambda url, dest, **kw: (True, "")
        self._old_install = app._install_ytdlp_wheel
        app._install_ytdlp_wheel = lambda wheel, target: (False, "permission")
        try:
            self.app._ytdlp_update_worker(force=True)
            self.app._ytdlp_update_worker(force=True)
        finally:
            app._install_ytdlp_wheel = self._old_install
        self.assertEqual(len(shown), 1)     # مرة واحدة مش مع كل محاولة
        self.assertTrue(self.app.statuses)

    def test_throttled_without_force(self):
        self.app._ytdlp_checked_at = __import__("time").time()
        called = {"n": 0}

        def info(**kw):
            called["n"] += 1
            return {}

        app._ytdlp_release_info = info
        self.app._ytdlp_update_worker(force=False)
        self.assertEqual(called["n"], 0)

    def test_network_down_is_quiet(self):
        app._ytdlp_release_info = lambda **kw: {}
        self.app._ytdlp_update_worker(force=True)
        self.assertEqual(self.app.statuses, [])


if __name__ == "__main__":
    unittest.main()
