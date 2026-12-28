"""اختبارات تحديث البرنامج نفسه (3.14.4).

بتشتغل من غير شبكة: GitHub والتنزيل والمثبّت كله بدائل محلية.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from test_core import app
except ImportError:                                    # python -m unittest tests.*
    from tests.test_core import app


def _next_version():
    """الإصدار اللي بعد إصدار البرنامج الحالي — بيتحسب وقت التشغيل عشان
    الاختبارات تفضل صح بعد كل بَمب لإصدار جديد."""
    parts = [int(x) for x in str(app.APP_VERSION).split(".")]
    return ".".join(str(p) for p in parts[:-1] + [parts[-1] + 1])


class _Resp:
    """رد HTTP وهمي — بنستخدمه بدل الشبكة."""

    def __init__(self, content=b"", status=200, chunks=None, url=None):
        self.content = content
        self.status_code = status
        self._chunks = chunks
        self.url = url
        self.closed = False

    def iter_content(self, chunk_size=65536):
        if self._chunks is None:
            if self.content:
                yield self.content
            return
        for c in self._chunks:
            yield c

    def close(self):
        self.closed = True


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _release(tag, prerelease=False, draft=False, assets=None, body="", page=None):
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "body": body,
        "html_url": page or ("https://github.com/aymankhalel1-ux/mini-IDM/releases/tag/" + tag),
        "published_at": "2026-12-25T07:51:18Z",
        "assets": assets or [],
    }


def _setup_asset(version, url=None, digest=None, name=None):
    asset = {
        "name": name or ("MiniIDM-Setup-%s.exe" % version),
        "browser_download_url": url or (
            "https://github.com/aymankhalel1-ux/mini-IDM/releases/download/v%s/%s"
            % (version, name or ("MiniIDM-Setup-%s.exe" % version))),
        "size": 45968497,
    }
    if digest:
        asset["digest"] = digest
    return asset


# ================= مقارنة الإصدارات =================
class TestVersionCompare(unittest.TestCase):
    def test_key(self):
        self.assertEqual(app._version_key("3.14.3"), (3, 14, 3, 0))
        self.assertEqual(app._version_key("v3.14.3"), (3, 14, 3, 0))
        self.assertEqual(app._version_key("3.14"), (3, 14, 0, 0))
        self.assertEqual(app._version_key(""), (0, 0, 0, 0))
        self.assertEqual(app._version_key(None), (0, 0, 0, 0))
        self.assertEqual(app._version_key("كلام"), (0, 0, 0, 0))

    def test_compare(self):
        self.assertEqual(app._compare_versions("3.14.4", "3.14.3"), 1)
        self.assertEqual(app._compare_versions("3.14.3", "3.14.4"), -1)
        self.assertEqual(app._compare_versions("3.14.3", "3.14.3"), 0)
        self.assertEqual(app._compare_versions("v3.14.3", "3.14.3"), 0)

    def test_numeric_not_lexical(self):
        # 3.9 أقدم من 3.10 — مقارنة نصية كانت هتغلط
        self.assertEqual(app._compare_versions("3.9", "3.10"), -1)
        self.assertEqual(app._compare_versions("3.10", "3.9"), 1)

    def test_missing_parts_are_zero(self):
        self.assertEqual(app._compare_versions("3.14", "3.14.0"), 0)
        self.assertEqual(app._compare_versions("3.14", "3.14.1"), -1)

    def test_suffix_ignored(self):
        self.assertEqual(app._compare_versions("3.14.3-beta", "3.14.3"), 0)
        self.assertEqual(app._compare_versions("3.14.4-beta", "3.14.3"), 1)


# ================= أمان اللينك =================
class TestSafeUrl(unittest.TestCase):
    def test_github_https_ok(self):
        self.assertTrue(app._safe_update_url(
            "https://github.com/aymankhalel1-ux/mini-IDM/releases/download/v1/x.exe"))
        self.assertTrue(app._safe_update_url(
            "https://api.github.com/repos/aymankhalel1-ux/mini-IDM/releases"))
        self.assertTrue(app._safe_update_url(
            "https://objects.githubusercontent.com/abc/def.exe"))

    def test_http_refused(self):
        self.assertFalse(app._safe_update_url(
            "http://github.com/aymankhalel1-ux/mini-IDM/releases/download/v1/x.exe"))

    def test_unknown_host_refused(self):
        self.assertFalse(app._safe_update_url("https://evil.example.com/x.exe"))

    def test_lookalike_host_refused(self):
        self.assertFalse(app._safe_update_url("https://github.com.evil.example/x.exe"))

    def test_userinfo_refused(self):
        self.assertFalse(app._safe_update_url("https://user:pw@github.com/x.exe"))

    def test_odd_port_refused(self):
        self.assertFalse(app._safe_update_url("https://github.com:8443/x.exe"))

    def test_other_schemes_refused(self):
        for url in ("file:///etc/passwd", "ftp://github.com/x.exe",
                    "javascript:alert(1)", "", None, "github.com/x.exe"):
            self.assertFalse(app._safe_update_url(url), url)


# ================= قراءة الـchecksums =================
class TestChecksums(unittest.TestCase):
    H = "89264e37cd6da27bdcbac95654dc7da22cb3851142e2bf8b42cfaed053b5048a"
    H2 = "023262735ecdb8a9e9e615ec5a3b3f5f4c7a8028cffa69365716a2b7ec8153dd"

    def test_plain_sha256sum_format(self):
        text = "%s  MiniIDM-Setup-3.14.4.exe\n" % self.H
        self.assertEqual(app._parse_checksums(text, "MiniIDM-Setup-3.14.4.exe"), self.H)

    def test_sha256sum_of_another_file_is_skipped(self):
        text = ("%s  MiniIDM-Extension-3.0.zip\n%s  MiniIDM-Setup-3.14.4.exe\n"
                % (self.H2, self.H))
        self.assertEqual(app._parse_checksums(text, "MiniIDM-Setup-3.14.4.exe"), self.H)

    def test_bsd_style(self):
        text = "SHA256 (MiniIDM-Setup-3.14.4.exe) = %s\n" % self.H
        self.assertEqual(app._parse_checksums(text, "MiniIDM-Setup-3.14.4.exe"), self.H)

    def test_notes_style_without_filename(self):
        text = "**الحجم:** 45,968,497 بايت · **sha256:** `%s`\n" % self.H
        self.assertEqual(app._parse_checksums(text, "MiniIDM-Setup-3.14.4.exe"), self.H)

    def test_uppercase_is_normalised(self):
        text = "%s  MiniIDM-Setup-3.14.4.exe\n" % self.H.upper()
        self.assertEqual(app._parse_checksums(text, "MiniIDM-Setup-3.14.4.exe"),
                         self.H.lower())

    def test_two_hashes_without_names_refused(self):
        text = "sha256: %s\nsha256: %s\n" % (self.H, self.H2)
        self.assertEqual(app._parse_checksums(text, "MiniIDM-Setup-3.14.4.exe"), "")

    def test_no_hash_refused(self):
        self.assertEqual(app._parse_checksums("مفيش هاش هنا", "x.exe"), "")
        self.assertEqual(app._parse_checksums("", "x.exe"), "")
        self.assertEqual(app._parse_checksums(None, "x.exe"), "")

    def test_short_hex_is_not_a_hash(self):
        self.assertEqual(app._parse_checksums("abc123  x.exe", "x.exe"), "")


# ================= اختيار الملف =================
class TestSetupAsset(unittest.TestCase):
    def test_picks_setup_over_extension(self):
        assets = [
            {"name": "MiniIDM-Extension-3.0.zip",
             "browser_download_url": "https://github.com/a/b/releases/download/v1/e.zip"},
            _setup_asset("3.14.4"),
        ]
        picked = app._pick_setup_asset(assets, "3.14.4")
        self.assertEqual(picked["name"], "MiniIDM-Setup-3.14.4.exe")

    def test_prefers_the_matching_version(self):
        assets = [_setup_asset("3.14.3"), _setup_asset("3.14.4")]
        self.assertEqual(app._pick_setup_asset(assets, "3.14.4")["name"],
                         "MiniIDM-Setup-3.14.4.exe")

    def test_insecure_url_refused(self):
        assets = [_setup_asset("3.14.4", url="http://github.com/a/b/x.exe")]
        self.assertEqual(app._pick_setup_asset(assets, "3.14.4"), {})

    def test_no_setup_returns_empty(self):
        assets = [{"name": "MiniIDM-Extension-3.0.zip",
                   "browser_download_url": "https://github.com/a/b/e.zip"}]
        self.assertEqual(app._pick_setup_asset(assets, "3.14.4"), {})
        self.assertEqual(app._pick_setup_asset([], "3.14.4"), {})


# ================= اختيار الإصدار =================
class TestPickRelease(unittest.TestCase):
    def test_picks_newest(self):
        releases = [_release("v3.14.2"), _release("v3.14.4"), _release("v3.14.3")]
        picked = app._pick_release(releases, "3.14.3")
        self.assertEqual(picked["version"], "3.14.4")

    def test_skips_drafts(self):
        releases = [_release("v3.15.0", draft=True), _release("v3.14.4")]
        self.assertEqual(app._pick_release(releases, "3.14.3")["version"], "3.14.4")

    def test_same_version_is_not_an_update(self):
        self.assertEqual(app._pick_release([_release("v3.14.3")], "3.14.3"), {})

    def test_downgrade_refused(self):
        # لو اللي على GitHub أقدم من الشغال، مفيش تحديث خالص
        self.assertEqual(app._pick_release([_release("v3.10")], "3.14.3"), {})
        self.assertEqual(app._pick_release([_release("v3.13.9")], "3.14.3"), {})

    def test_prerelease_only_repo_still_offers_update(self):
        """المشروع بينشر إصداراته كلها «تجريبي». لو تجاهلناها، الفحص هيشوف
        إصدار قديم (latest الرسمي) وهيحاول ينزّل أقدم من الشغال."""
        releases = [_release("v3.14.4", prerelease=True), _release("v3.14.3", prerelease=True)]
        picked = app._pick_release(releases, "3.14.3")
        self.assertEqual(picked["version"], "3.14.4")
        self.assertTrue(picked["prerelease"])

    def test_old_release_does_not_beat_the_current_one(self):
        releases = [_release("v3.10"), _release("v3.14.3")]
        self.assertEqual(app._pick_release(releases, "3.14.3"), {})

    def test_junk_tags_ignored(self):
        releases = [{"tag_name": "nightly", "draft": False},
                    {"tag_name": "", "draft": False},
                    _release("v3.14.4")]
        self.assertEqual(app._pick_release(releases, "3.14.3")["version"], "3.14.4")

    def test_empty(self):
        self.assertEqual(app._pick_release([], "3.14.3"), {})
        self.assertEqual(app._pick_release(None, "3.14.3"), {})

    def test_page_and_notes_kept(self):
        picked = app._pick_release([_release("v3.14.4", body="ملاحظات")], "3.14.3")
        self.assertEqual(picked["notes"], "ملاحظات")
        self.assertIn("v3.14.4", picked["page"])

    # ---- سياسة قناة التحديث: مستقر / تجريبي ----
    def test_stable_channel_ignores_a_higher_prerelease(self):
        """فيه إصدار مستقر: بناخد أعلى مستقر بس، وprerelease الأعلى منه بيتخطى."""
        releases = [_release("v3.15.0", prerelease=True), _release("v3.14.4")]
        picked = app._pick_release(releases, "3.14.3")
        self.assertEqual(picked["version"], "3.14.4")
        self.assertFalse(picked["prerelease"])
        self.assertEqual(picked["channel"], "stable")

    def test_prerelease_only_repo_still_updates(self):
        """مفيش مستقر خالص: بنرجع لأعلى prerelease عشان التحديث ما يتعطّلش."""
        releases = [_release("v3.15.0", prerelease=True),
                    _release("v3.14.4", prerelease=True)]
        picked = app._pick_release(releases, "3.14.3")
        self.assertEqual(picked["version"], "3.15.0")
        self.assertTrue(picked["prerelease"])
        self.assertEqual(picked["channel"], "prerelease")

    def test_prerelease_channel_takes_the_highest_of_both(self):
        """«قناة تجريبية» مفعّلة: الأعلى من الاتنين حتى لو فيه مستقر."""
        releases = [_release("v3.14.4"), _release("v3.15.0", prerelease=True)]
        picked = app._pick_release(releases, "3.14.3", allow_prerelease=True)
        self.assertEqual(picked["version"], "3.15.0")
        self.assertTrue(picked["prerelease"])

    def test_higher_prerelease_does_not_hide_the_lower_stable(self):
        """الأعلى prerelease والأقل مستقر — والاتنين أحدث من الشغال:
        الافتراضي بياخد المستقر الأقل، مش الـprerelease الأعلى."""
        releases = [_release("v3.15.0", prerelease=True), _release("v3.14.4")]
        picked = app._pick_release(releases, "3.14.3")
        self.assertEqual(picked["version"], "3.14.4")
        self.assertEqual(picked["tag"], "v3.14.4")

    def test_higher_prerelease_never_wins_on_the_stable_channel(self):
        """نفس الحالة بس الشغال هو المستقر نفسه: مفيش تحديث (مافيش downgrade
        ولا ترقية لـprerelease من غير ما المستخدم يطلبها)."""
        releases = [_release("v3.15.0", prerelease=True), _release("v3.14.4")]
        self.assertEqual(app._pick_release(releases, "3.14.4"), {})
        self.assertEqual(
            app._pick_release(releases, "3.14.4", allow_prerelease=True)["version"],
            "3.15.0")

    def test_prerelease_channel_never_downgrades(self):
        releases = [_release("v3.14.2", prerelease=True), _release("v3.14.4")]
        self.assertEqual(app._pick_release(releases, "3.14.4", allow_prerelease=True), {})

    def test_drafts_are_skipped_on_both_channels(self):
        releases = [_release("v9.9.9", draft=True, prerelease=True),
                    _release("v3.14.4")]
        self.assertEqual(
            app._pick_release(releases, "3.14.3", allow_prerelease=True)["version"],
            "3.14.4")

    def test_prerelease_is_off_by_default(self):
        import inspect
        default = inspect.signature(app._pick_release).parameters["allow_prerelease"].default
        self.assertIs(default, False)


# ================= التنزيل والتحقق من الهاش =================
class TestDownloadInstaller(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-dl-")
        self.dest = os.path.join(self.tmp, "MiniIDM-Setup.exe")
        self.data = b"MZ" + b"\x00" * 5000
        self.url = ("https://github.com/aymankhalel1-ux/mini-IDM/releases/download/"
                    "v3.14.4/MiniIDM-Setup-3.14.4.exe")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_good_hash_saves_file(self):
        chunks = [self.data[:1000], self.data[1000:]]
        ok, why = app._download_installer(
            self.url, self.dest, _sha(self.data),
            http=lambda u: _Resp(chunks=chunks, url=u))
        self.assertEqual((ok, why), (True, ""))
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), self.data)
        self.assertFalse(os.path.exists(self.dest + ".part"))

    def test_bad_hash_deletes_the_file(self):
        ok, why = app._download_installer(
            self.url, self.dest, "0" * 64,
            http=lambda u: _Resp(content=self.data, url=u))
        self.assertEqual((ok, why), (False, "hash"))
        self.assertFalse(os.path.exists(self.dest))
        self.assertFalse(os.path.exists(self.dest + ".part"))

    def test_http_url_refused_without_any_request(self):
        called = {"n": 0}

        def getter(u):
            called["n"] += 1
            return _Resp(content=self.data)

        ok, why = app._download_installer(
            "http://github.com/a/b/x.exe", self.dest, _sha(self.data), http=getter)
        self.assertEqual((ok, why), (False, "badurl"))
        self.assertEqual(called["n"], 0)

    def test_redirect_to_http_refused(self):
        ok, why = app._download_installer(
            self.url, self.dest, _sha(self.data),
            http=lambda u: _Resp(content=self.data, url="http://github.com/x.exe"))
        self.assertEqual((ok, why), (False, "badurl"))
        self.assertFalse(os.path.exists(self.dest))

    def test_oversized_refused(self):
        big = b"x" * 5000
        ok, why = app._download_installer(
            self.url, self.dest, _sha(big), max_bytes=1000,
            http=lambda u: _Resp(chunks=[big[:4000], big[4000:]], url=u))
        self.assertEqual((ok, why), (False, "toobig"))
        self.assertFalse(os.path.exists(self.dest))

    def test_empty_refused(self):
        ok, why = app._download_installer(
            self.url, self.dest, _sha(b""),
            http=lambda u: _Resp(content=b"", url=u))
        self.assertEqual((ok, why), (False, "empty"))

    def test_http_error(self):
        ok, why = app._download_installer(
            self.url, self.dest, _sha(self.data),
            http=lambda u: _Resp(content=self.data, status=404, url=u))
        self.assertEqual((ok, why), (False, "http"))

    def test_network_error(self):
        def boom(u):
            raise OSError("down")

        ok, why = app._download_installer(self.url, self.dest, _sha(self.data), http=boom)
        self.assertEqual((ok, why), (False, "network"))
        self.assertFalse(os.path.exists(self.dest))

    def test_missing_or_bad_hash_refused(self):
        for value in ("", None, "abc", "z" * 64):
            ok, why = app._download_installer(
                self.url, self.dest, value,
                http=lambda u: _Resp(content=self.data, url=u))
            self.assertEqual((ok, why), (False, "nohash"), value)


# ================= مصدر الهاش =================
class TestAssetSha256(unittest.TestCase):
    H = "89264e37cd6da27bdcbac95654dc7da22cb3851142e2bf8b42cfaed053b5048a"

    def test_digest_from_api(self):
        asset = _setup_asset("3.14.4", digest="sha256:" + self.H)
        self.assertEqual(app._asset_sha256(asset, {}), self.H)

    def test_checksums_asset(self):
        asset = _setup_asset("3.14.4")
        sums = {"name": "SHA256SUMS.txt",
                "browser_download_url": "https://github.com/a/b/releases/download/v1/SHA256SUMS.txt"}
        release = {"assets": [asset, sums], "notes": ""}
        text = ("%s  MiniIDM-Setup-3.14.4.exe\n" % self.H).encode()
        got = app._asset_sha256(asset, release, http=lambda u: _Resp(content=text, url=u))
        self.assertEqual(got, self.H)

    def test_notes_fallback(self):
        asset = _setup_asset("3.14.4")
        release = {"assets": [asset], "notes": "**sha256:** `%s`" % self.H}
        self.assertEqual(app._asset_sha256(asset, release), self.H)

    def test_nothing_found(self):
        asset = _setup_asset("3.14.4")
        self.assertEqual(app._asset_sha256(asset, {"assets": [asset], "notes": "لا شيء"}), "")

    def test_bad_digest_ignored(self):
        asset = _setup_asset("3.14.4", digest="sha256:xyz")
        self.assertEqual(app._asset_sha256(asset, {}), "")


# ================= المثبّت =================
class TestInstallerFlags(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-inst-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, name, head):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as f:
            f.write(head + b"\x00" * 200)
        return path

    def test_inno_gets_inno_flags(self):
        path = self._write("inno.exe", b"MZ" + b"Inno Setup Setup Data (6.2.0)")
        flags = app._installer_flags(path)
        self.assertIn("/VERYSILENT", flags)
        self.assertIn("/SUPPRESSMSGBOXES", flags)
        self.assertNotIn("/S", flags)

    def test_nsis_gets_slash_s(self):
        path = self._write("nsis.exe", b"MZ" + b"Nullsoft Install System")
        self.assertEqual(app._installer_flags(path), ["/S"])

    def test_unknown_defaults_to_slash_s(self):
        path = self._write("other.exe", b"MZ" + b"nothing to see")
        self.assertEqual(app._installer_flags(path), ["/S"])


class TestRunInstaller(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-run-")
        self.path = os.path.join(self.tmp, "MiniIDM-Setup.exe")
        with open(self.path, "wb") as f:
            f.write(b"MZ")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_missing_file(self):
        ok, why = app._run_installer(os.path.join(self.tmp, "nope.exe"))
        self.assertEqual((ok, why), (False, "missing"))

    def test_runs_with_flags(self):
        seen = {}
        ok, why = app._run_installer(self.path, flags=["/S"],
                                     spawn=lambda args, **kw: seen.setdefault("args", args))
        self.assertEqual((ok, why), (True, ""))
        self.assertEqual(seen["args"], [self.path, "/S"])

    def test_spawn_failure(self):
        def boom(args, **kw):
            raise OSError("nope")

        ok, why = app._run_installer(self.path, flags=["/S"], spawn=boom)
        self.assertEqual((ok, why), (False, "run"))


# ================= الفحص في الخلفية =================
class _FakeRoot:
    def after(self, ms, fn=None, *a):
        if callable(fn):
            fn()
        return "id"


class _UpdApp:
    """بديل صغير للبرنامج: بيسجّل الحالة بدل الواجهة."""

    APP_UPDATE_REASONS = app.DownloadManagerApp.APP_UPDATE_REASONS
    _app_update_reason_text = app.DownloadManagerApp._app_update_reason_text
    _app_update_status = lambda self, text: self.statuses.append(text)
    _app_update_worker = app.DownloadManagerApp._app_update_worker
    _install_app_update = app.DownloadManagerApp._install_app_update
    _start_update_installer = app.DownloadManagerApp._start_update_installer
    _report_installed_update = app.DownloadManagerApp._report_installed_update
    _save_window_state = lambda self: True
    _log_error = lambda self, text: self.errors.append(text)

    def __init__(self):
        self.statuses = []
        self.errors = []
        self.offers = []
        self.prompts = []
        self.quits = []
        self.root = _FakeRoot()
        self._quit_app = lambda: self.quits.append(True)
        self._active_job = None
        self._app_update_checked_at = 0.0
        self._app_update_busy = False
        self._skip_updates = False
        self.APP_UPDATE_IDLE_WAIT = 0

    # الدالتين دول بيتعملوا patch في الاختبارات
    def _app_update_offer_link(self, version, page, url):
        self.offers.append({"version": version, "page": page, "url": url})

    def _app_update_prompt_install(self, version, path):
        self.prompts.append({"version": version, "path": path})


class TestUpdateWorker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-upd-")
        self.marker = os.path.join(self.tmp, "app-update.json")
        self._old_marker = app._app_update_marker_path
        app._app_update_marker_path = lambda: self.marker
        self._old_releases = app._app_releases
        self._old_sha = app._asset_sha256
        self._old_dl = app._download_installer
        self._old_run = app._run_installer
        self.app = _UpdApp()
        self.data = b"MZ" + b"\x00" * 3000
        self.sha = _sha(self.data)

    def tearDown(self):
        app._app_update_marker_path = self._old_marker
        app._app_releases = self._old_releases
        app._asset_sha256 = self._old_sha
        app._download_installer = self._old_dl
        app._run_installer = self._old_run
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _newer(self, digest=True, body="", assets=None):
        # الإصدار "الأحدث" بيتحسب من إصدار البرنامج الحالي، عشان الاختبار
        # يفضل صح بعد كل بَمب لإصدار جديد.
        nv = _next_version()
        asset = _setup_asset(nv)
        release = _release("v" + nv, assets=assets if assets is not None else [asset],
                           body=body)
        app._app_releases = lambda **kw: [release]
        app._asset_sha256 = lambda a, r=None, **kw: self.sha if digest else ""
        return release

    def test_network_down_is_quiet(self):
        app._app_releases = lambda **kw: []
        self.app._app_update_worker(force=True)
        self.assertEqual(self.app.statuses, [])

    def test_throttled_within_24h(self):
        called = {"n": 0}

        def releases(**kw):
            called["n"] += 1
            return []

        app._app_releases = releases
        self.app._app_update_checked_at = time.time()
        self.app._app_update_worker(force=False)
        self.assertEqual(called["n"], 0)

    def test_force_ignores_the_interval(self):
        called = {"n": 0}

        def releases(**kw):
            called["n"] += 1
            return []

        app._app_releases = releases
        self.app._app_update_checked_at = time.time()
        self.app._app_update_worker(force=True)
        self.assertEqual(called["n"], 1)

    def test_skip_updates_blocks_the_automatic_check(self):
        called = {"n": 0}

        def releases(**kw):
            called["n"] += 1
            return []

        app._app_releases = releases
        self.app._skip_updates = True
        self.app._app_update_worker(force=False)
        self.assertEqual(called["n"], 0)

    def test_skip_updates_does_not_block_a_manual_check(self):
        called = {"n": 0}

        def releases(**kw):
            called["n"] += 1
            return []

        app._app_releases = releases
        self.app._skip_updates = True
        self.app._app_update_worker(force=True)
        self.assertEqual(called["n"], 1)

    def test_waits_for_the_running_download(self):
        app._app_releases = lambda **kw: self.fail("ما لمسش الشبكة")
        self.app._active_job = {"id": 1}
        self.app._app_update_worker(force=True)
        self.assertEqual(self.app.statuses, [])

    def test_same_version_offers_nothing(self):
        app._app_releases = lambda **kw: [_release("v" + app.APP_VERSION)]
        app._download_installer = lambda *a, **k: self.fail("مافيش تحديث")
        self.app._app_update_worker(force=True)
        self.assertEqual(self.app.prompts, [])
        self.assertEqual(self.app.offers, [])
        self.assertTrue(any("أحدث" in s for s in self.app.statuses))

    def test_same_version_is_silent_when_automatic(self):
        app._app_releases = lambda **kw: [_release("v" + app.APP_VERSION)]
        self.app._app_update_worker(force=False)
        self.assertEqual(self.app.statuses, [])

    def test_older_version_refused(self):
        """الـdowngrade: اللي على GitHub أقدم من الشغال — مفيش تنزيل."""
        app._app_releases = lambda **kw: [_release("v3.10")]
        app._download_installer = lambda *a, **k: self.fail("ما ينزّلش إصدار أقدم")
        self.app._app_update_worker(force=True)
        self.assertEqual(self.app.prompts, [])
        self.assertEqual(self.app.offers, [])
        self.assertTrue(any("أحدث" in s for s in self.app.statuses))

    def test_manual_check_says_up_to_date(self):
        app._app_releases = lambda **kw: [_release("v" + app.APP_VERSION)]
        self.app._app_update_worker(force=True)
        self.assertTrue(any("أحدث" in s for s in self.app.statuses))

    def test_no_hash_refuses_without_downloading(self):
        self._newer(digest=False)
        app._download_installer = lambda *a, **k: self.fail("ما ينزّلش من غير هاش")
        self.app._app_update_worker(force=True)
        self.assertTrue(any("checksum" in s for s in self.app.statuses))
        self.assertEqual(self.app.prompts, [])

    def test_no_setup_asset_refused(self):
        self._newer(assets=[{"name": "MiniIDM-Extension-3.0.zip",
                             "browser_download_url": "https://github.com/a/b/e.zip"}])
        app._download_installer = lambda *a, **k: self.fail("مافيش مثبّت")
        self.app._app_update_worker(force=True)
        self.assertTrue(any("تثبيت" in s for s in self.app.statuses))

    def test_linux_only_offers_the_link(self):
        self._newer()
        app._download_installer = lambda *a, **k: self.fail("مش بينزّل على لينكس")
        with mock.patch.object(app.os, "name", "posix"):
            self.app._app_update_worker(force=True)
        self.assertEqual(len(self.app.offers), 1)
        self.assertEqual(self.app.offers[0]["version"], _next_version())
        self.assertIn("v" + _next_version(), self.app.offers[0]["page"])
        self.assertEqual(self.app.prompts, [])

    def test_windows_downloads_verifies_then_asks(self):
        self._newer()
        seen = {}

        def fake_download(url, dest, sha, **kw):
            seen["url"], seen["sha"] = url, sha
            with open(dest, "wb") as f:
                f.write(self.data)
            return True, ""

        app._download_installer = fake_download
        with mock.patch.object(app.os, "name", "nt"):
            self.app._app_update_worker(force=True)
        self.assertEqual(seen["sha"], self.sha)
        self.assertIn("github.com", seen["url"])
        self.assertEqual(len(self.app.prompts), 1)
        self.assertTrue(os.path.isfile(self.app.prompts[0]["path"]))
        self.assertTrue(any("الهاش مطابق" in s for s in self.app.statuses))

    def test_download_failure_is_reported_and_installs_nothing(self):
        self._newer()
        app._download_installer = lambda *a, **k: (False, "hash")
        with mock.patch.object(app.os, "name", "nt"):
            self.app._app_update_worker(force=True)
        self.assertEqual(self.app.prompts, [])
        self.assertTrue(any("sha256" in s for s in self.app.statuses))

    def test_network_failure_is_reported(self):
        self._newer()
        app._download_installer = lambda *a, **k: (False, "network")
        with mock.patch.object(app.os, "name", "nt"):
            self.app._app_update_worker(force=True)
        self.assertTrue(any("الإنترنت" in s for s in self.app.statuses))
        self.assertEqual(self.app.prompts, [])

    def test_busy_flag_is_cleared(self):
        self._newer()
        app._download_installer = lambda *a, **k: (False, "network")
        with mock.patch.object(app.os, "name", "nt"):
            self.app._app_update_worker(force=True)
        self.assertFalse(self.app._app_update_busy)

    def test_checked_at_is_saved(self):
        app._app_releases = lambda **kw: []
        self.app._app_update_worker(force=True)
        self.assertGreater(self.app._app_update_checked_at, 0)


class TestUpdateChannelSetting(unittest.TestCase):
    """«قناة تجريبية» في قائمة الملف: الافتراضي مقفول، بيتحفظ، والـworker بيستخدمه."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-chan-")
        self.marker = os.path.join(self.tmp, "app-update.json")
        self._old_marker = app._app_update_marker_path
        app._app_update_marker_path = lambda: self.marker
        self._old_releases = app._app_releases
        self._old_sha = app._asset_sha256
        self.app = _UpdApp()

    def tearDown(self):
        app._app_update_marker_path = self._old_marker
        app._app_releases = self._old_releases
        app._asset_sha256 = self._old_sha
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _releases(self):
        nv = _next_version()
        stable = _release("v" + nv, assets=[_setup_asset(nv)])
        higher = _release("v9.0.0", prerelease=True,
                          assets=[_setup_asset("9.0.0")])
        app._app_releases = lambda **kw: [higher, stable]
        app._asset_sha256 = lambda a, r=None, **kw: _sha(b"MZ")
        return nv

    def test_worker_offers_the_stable_release_by_default(self):
        nv = self._releases()
        with mock.patch.object(app.os, "name", "posix"):
            self.app._app_update_worker(force=True)
        self.assertEqual([o["version"] for o in self.app.offers], [nv])

    def test_worker_offers_the_prerelease_when_the_channel_is_on(self):
        self._releases()
        self.app._prerelease_channel = True
        with mock.patch.object(app.os, "name", "posix"):
            self.app._app_update_worker(force=True)
        self.assertEqual([o["version"] for o in self.app.offers], ["9.0.0"])

    def test_toggle_sets_the_flag_and_saves_the_state(self):
        a = object.__new__(app.DownloadManagerApp)
        a._prerelease_var = types.SimpleNamespace(get=lambda: True)
        saved = []
        a._save_window_state = lambda: saved.append(True)
        a._on_prerelease_channel_toggle()
        self.assertTrue(a._prerelease_channel)
        self.assertEqual(saved, [True])

    def test_toggle_off(self):
        a = object.__new__(app.DownloadManagerApp)
        a._prerelease_channel = True
        a._prerelease_var = types.SimpleNamespace(get=lambda: False)
        a._save_window_state = lambda: None
        a._on_prerelease_channel_toggle()
        self.assertFalse(a._prerelease_channel)

    def test_collect_state_has_the_channel_off_by_default(self):
        a = object.__new__(app.DownloadManagerApp)
        a.root = types.SimpleNamespace(geometry=lambda: "700x620+0+0",
                                       state=lambda: "normal")
        a.jobs = []
        a._queue_lock = threading.Lock()
        self.assertFalse(a._collect_state()["prerelease_channel"])

    def test_collect_state_writes_the_channel(self):
        a = object.__new__(app.DownloadManagerApp)
        a.root = types.SimpleNamespace(geometry=lambda: "700x620+0+0",
                                       state=lambda: "normal")
        a.jobs = []
        a._queue_lock = threading.Lock()
        a._prerelease_channel = True
        self.assertTrue(a._collect_state()["prerelease_channel"])

    def test_saved_state_restores_the_channel(self):
        a = object.__new__(app.DownloadManagerApp)
        a._prerelease_channel = False
        a._saved_state = {"prerelease_channel": True}
        seen = []
        a._prerelease_var = types.SimpleNamespace(set=seen.append)
        a._skip_updates_var = types.SimpleNamespace(set=lambda v: None)
        a._speed_var = types.SimpleNamespace(set=lambda v: None)
        a._speed_limit = 0
        a._parts_value = 8
        a._apply_saved_state()
        self.assertTrue(a._prerelease_channel)
        self.assertEqual(seen, [True])


class TestInstallerHelper(unittest.TestCase):
    """النسخة المساعدة: المثبّت ما يقدرش يستبدل الـexe وهو شغال."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-hlp-")
        self.path = os.path.join(self.tmp, "MiniIDM-Setup-3.14.4.exe")
        with open(self.path, "wb") as f:
            f.write(b"MZ" + b"Nullsoft Install System")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_helper_is_spawned_with_the_flag(self):
        seen = {}
        ok = app._spawn_installer_helper(
            self.path, ["/S"], spawn=lambda args, **kw: seen.setdefault("args", args))
        self.assertTrue(ok)
        self.assertEqual(seen["args"],
                         [app.sys.executable, app.APP_UPDATE_APPLY_FLAG, self.path, "/S"])

    def test_helper_spawn_failure(self):
        def boom(args, **kw):
            raise OSError("nope")

        self.assertFalse(app._spawn_installer_helper(self.path, ["/S"], spawn=boom))

    def test_helper_process_runs_the_installer_after_the_delay(self):
        seen = {}
        was = app._apply_update_from_args(
            [app.APP_UPDATE_APPLY_FLAG, self.path, "/S"],
            spawn=lambda args, **kw: seen.setdefault("args", args), delay=0)
        self.assertTrue(was)
        self.assertEqual(seen["args"], [self.path, "/S"])

    def test_helper_process_ignores_other_launches(self):
        seen = {}
        was = app._apply_update_from_args(
            ["--startup"], spawn=lambda args, **kw: seen.setdefault("args", args), delay=0)
        self.assertFalse(was)
        self.assertEqual(seen, {})

    def test_helper_process_without_path_does_nothing(self):
        seen = {}
        self.assertTrue(app._apply_update_from_args(
            [app.APP_UPDATE_APPLY_FLAG], spawn=lambda args, **kw: seen.setdefault("a", args),
            delay=0))
        self.assertEqual(seen, {})

    def test_start_uses_the_helper_on_windows(self):
        seen = {}
        old = app._spawn_installer_helper
        app._spawn_installer_helper = lambda p, f=None, **kw: seen.setdefault("p", (p, f)) and True
        try:
            with mock.patch.object(app.os, "name", "nt"):
                ok, why = app.DownloadManagerApp._start_update_installer(None, self.path)
        finally:
            app._spawn_installer_helper = old
        self.assertEqual((ok, why), (True, ""))
        self.assertEqual(seen["p"][0], self.path)
        self.assertEqual(seen["p"][1], ["/S"])          # NSIS

    def test_start_missing_file(self):
        ok, why = app.DownloadManagerApp._start_update_installer(
            None, os.path.join(self.tmp, "nope.exe"))
        self.assertEqual((ok, why), (False, "missing"))

    def test_start_reports_a_failed_spawn(self):
        old = app._spawn_installer_helper
        app._spawn_installer_helper = lambda p, f=None, **kw: False
        try:
            with mock.patch.object(app.os, "name", "nt"):
                ok, why = app.DownloadManagerApp._start_update_installer(None, self.path)
        finally:
            app._spawn_installer_helper = old
        self.assertEqual((ok, why), (False, "run"))


class TestInstallAndReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-mrk-")
        self.marker = os.path.join(self.tmp, "app-update.json")
        self._old_marker = app._app_update_marker_path
        app._app_update_marker_path = lambda: self.marker
        self._old_run = app._run_installer
        self.app = _UpdApp()

    def tearDown(self):
        app._app_update_marker_path = self._old_marker
        app._run_installer = self._old_run
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_install_runs_the_setup_and_quits(self):
        seen = {}
        self.app._start_update_installer = lambda path: (seen.setdefault("path", path), (True, ""))[1]
        ok = self.app._install_app_update("3.14.4", "/tmp/MiniIDM-Setup.exe")
        self.assertTrue(ok)
        self.assertEqual(seen["path"], "/tmp/MiniIDM-Setup.exe")
        self.assertEqual(self.app.quits, [True])
        self.assertEqual(app._read_app_update_marker().get("version"), "3.14.4")

    def test_install_failure_keeps_the_app_open(self):
        self.app._start_update_installer = lambda path: (False, "run")
        ok = self.app._install_app_update("3.14.4", "/tmp/MiniIDM-Setup.exe")
        self.assertFalse(ok)
        self.assertEqual(self.app.quits, [])
        self.assertEqual(app._read_app_update_marker(), {})
        self.assertTrue(any("المثبّت" in s for s in self.app.statuses))

    def test_installed_message_after_restart(self):
        app._write_app_update_marker(app.APP_VERSION)
        self.app._report_installed_update()
        self.assertTrue(any("تم تثبيت" in s for s in self.app.statuses))
        self.assertEqual(app._read_app_update_marker(), {})     # ما تتكررش

    def test_no_message_when_the_version_did_not_change(self):
        app._write_app_update_marker("9.9.9")
        self.app._report_installed_update()
        self.assertEqual(self.app.statuses, [])
        self.assertEqual(app._read_app_update_marker(), {})

    def test_no_marker_no_message(self):
        self.app._report_installed_update()
        self.assertEqual(self.app.statuses, [])


if __name__ == "__main__":
    unittest.main()
