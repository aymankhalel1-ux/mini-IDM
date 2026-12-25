"""اختبارات تأمين 3.14.2: /ping، حدود المعدّل، التحويلات، وتثبيت العنوان.

بتستخدم نفس البدائل (tkinter الوهمي و_FakeApp) اللي في test_core، عشان
تشتغل من غير واجهة ومن غير ما تحتاج ويندوز.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from test_core import _FakeApp, _FakeHandler, app
except ImportError:                                    # python -m unittest tests.*
    from tests.test_core import _FakeApp, _FakeHandler, app


class TestSecurityHardening(unittest.TestCase):
    """3.14.2: /ping تحت فحص الأصل، حدود معدّل لكل مسار، تحويلات مفحوصة،
    وتثبيت العنوان بعد الاتصال (DNS rebinding)."""

    def setUp(self):
        import tempfile, threading
        self.tmp = tempfile.mkdtemp(prefix="miniidm-hard-")
        self.fake = _FakeApp(self.tmp)
        self.fake._rate_buckets = {}
        self.fake._reject_log = {}
        self.fake._penalty_until = {}
        self.fake._penalty_level = {}
        self.fake._rate_lock = threading.Lock()
        self.fake._api_token = None

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------- /ping ----------
    def test_ping_rejects_web_page_origins(self):
        ok = self.fake._api_open_ok
        self.assertTrue(ok(_FakeHandler({"Host": "127.0.0.1:8765"})))
        self.assertTrue(ok(_FakeHandler({"Host": "127.0.0.1:8765",
                                         "Origin": "chrome-extension://abc"})))
        self.assertFalse(ok(_FakeHandler({"Host": "127.0.0.1:8765",
                                          "Origin": "https://evil.example"})))
        self.assertFalse(ok(_FakeHandler({"Host": "127.0.0.1:8765",
                                          "Sec-Fetch-Site": "cross-site"})))
        self.assertFalse(ok(_FakeHandler({"Host": "evil.example:8765"})))

    def test_ping_response_has_no_user_field(self):
        """رد /ping ما بقاش فيه اسم مستخدم ويندوز."""
        import inspect
        src = inspect.getsource(app.DownloadManagerApp._start_extension_listener)
        self.assertNotIn('"user":', src)
        self.assertIn('"instance"', src)
        # المعرّف هاش مش الاسم
        ident = app.DownloadManagerApp._instance_id()
        self.assertEqual(len(ident), 12)
        self.assertNotIn(app.DownloadManagerApp._instance_user or "x", ident)

    def test_reset_binding_clears_the_token(self):
        """إعادة ضبط الربط بتمسح التوكن، فأول توكن جديد يتربط من الأول."""
        self.fake._api_token = "tok-old"
        self.fake._reset_binding()
        self.assertIsNone(self.fake._api_token)
        # بعد الضبط: توكن جديد بيتقبل ويتحفظ
        self.assertTrue(self.fake._token_ok(
            _FakeHandler({"X-MiniIDM-Token": "tok-new"})))
        self.assertEqual(self.fake._api_token, "tok-new")

    # ---------- حدود المعدّل ----------
    def test_rate_limit_is_per_path(self):
        for _ in range(app.RATE_LIMITS["add"]):
            self.assertTrue(self.fake._rate_ok("add", "local:127.0.0.1"))
        self.assertFalse(self.fake._rate_ok("add", "local:127.0.0.1"))
        # مسار تاني من نفس المصدر لسه شغال
        self.assertTrue(self.fake._rate_ok("ping", "local:127.0.0.1"))

    def test_rejected_page_requests_do_not_use_the_extension_budget(self):
        """موقع بيلف ٤٥ طلب على /ping ما بيأثرش على /add."""
        evil = {"Host": "127.0.0.1:8765", "Origin": "https://evil.example"}
        for _ in range(45):
            self.assertFalse(self.fake._api_open_ok(_FakeHandler(evil), "ping"))
        # الطلبات الشرعية (الإضافة) لسه شغالة زي ما هي
        for _ in range(app.RATE_LIMITS["add"] - 1):
            self.assertTrue(self.fake._rate_ok("add", "local:127.0.0.1"))
        self.assertTrue(self.fake._api_auth_ok(
            _FakeHandler({"Host": "127.0.0.1:8765",
                          "Origin": "chrome-extension://abc"}), "add"))

    def test_repeated_rejects_get_an_escalating_penalty(self):
        evil = _FakeHandler({"Host": "127.0.0.1:8765", "Origin": "https://evil.example"})
        for _ in range(app.REJECT_FREE + 1):
            self.assertFalse(self.fake._api_open_ok(evil, "ping"))
        # المصدر ده بقى محبوس، حتى على مسار مفتوح
        self.assertFalse(self.fake._rate_ok("ping", "origin:https://evil.example"))
        # المصدر المحلي مش متأثر
        self.assertTrue(self.fake._rate_ok("ping", "local:127.0.0.1"))

    # ---------- التحويلات ----------
    def _serve(self, routes, status=200):
        """سيرفر محلي: routes = {path: handler(handler)}."""
        import http.server, socketserver, threading
        hits = []

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                hits.append(self.path)
                fn = routes.get(self.path.split("?")[0])
                if fn is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                fn(self)

        srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return port, hits

    def test_redirect_to_internal_address_is_refused(self):
        def redirect(h):
            h.send_response(302)
            h.send_header("Location", "http://internal-box.local/secret")
            h.send_header("Content-Length", "0")
            h.end_headers()

        port, hits = self._serve({"/go": redirect})
        # أول رابط "عام" (بنسمح بيه في الاختبار)، والهدف الداخلي لازم يترفض
        self.fake._url_is_internal = lambda url: "internal-box" in url
        self.fake._ip_is_internal = lambda ip: False
        with self.assertRaises(RuntimeError) as ctx:
            self.fake._safe_request("GET", "http://127.0.0.1:%d/go" % port, timeout=5)
        self.assertIn("الشبكة الداخلية", str(ctx.exception))

    def test_redirect_loop_stops_after_the_limit(self):
        def loop(h):
            h.send_response(302)
            h.send_header("Location", "/loop")
            h.send_header("Content-Length", "0")
            h.end_headers()

        port, hits = self._serve({"/loop": loop})
        self.fake._url_is_internal = lambda url: False
        self.fake._ip_is_internal = lambda ip: False
        with self.assertRaises(RuntimeError) as ctx:
            self.fake._safe_request("GET", "http://127.0.0.1:%d/loop" % port, timeout=5)
        self.assertIn("تحويلات كتير", str(ctx.exception))
        self.assertLessEqual(len(hits), app.MAX_REDIRECTS + 1)

    def test_connected_peer_address_is_checked(self):
        """DNS rebinding: الاسم عدّى الفحص، لكن IP الاتصال نفسه داخلي."""
        def ok(h):
            body = b"secret"
            h.send_response(200)
            h.send_header("Content-Type", "text/plain")
            h.send_header("Content-Length", str(len(body)))
            h.end_headers()
            h.wfile.write(body)

        port, hits = self._serve({"/x": ok})
        self.fake._url_is_internal = lambda url: False      # الفحص الأول عدّى
        # peername الحقيقي على 127.0.0.1 لازم يترفض
        with self.assertRaises(RuntimeError) as ctx:
            self.fake._safe_request("GET", "http://127.0.0.1:%d/x" % port, timeout=5)
        self.assertIn("داخلي", str(ctx.exception))

    def test_ip_is_internal_covers_the_ranges(self):
        for ip in ("127.0.0.1", "192.168.1.5", "10.0.0.9", "172.16.3.4",
                   "169.254.169.254", "::1", "0.0.0.0"):
            self.assertTrue(self.fake._ip_is_internal(ip), ip)
        for ip in ("93.184.216.34", "8.8.8.8", "2606:4700::1111", "", None):
            self.assertFalse(self.fake._ip_is_internal(ip), ip)

    def test_download_start_rechecks_the_url(self):
        """رابط اتضاف وهو عام، وبقى داخلي قبل التنفيذ: لازم يتوقف."""
        import threading
        self.fake._url_is_internal = lambda url: "rebind" in url
        job = {"url": "http://rebind.example/x.zip", "headers": {},
               "pause_event": threading.Event(), "progress": 0.0,
               "status_text": "", "removed": False, "attempts": 0, "title": ""}
        with self.assertRaises(RuntimeError) as ctx:
            self.fake._download_auto(job)
        self.assertIn("الشبكة الداخلية", str(ctx.exception))


class TestLiveServer(unittest.TestCase):
    """سيرفر حقيقي على منفذ مؤقت: نفس الهيدرز اللي المتصفح والإضافة بيبعتوها."""

    @classmethod
    def setUpClass(cls):
        import socket, tempfile, threading, time
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        cls.tmp = tempfile.mkdtemp(prefix="miniidm-live-")
        cls.app = _FakeApp(cls.tmp)
        cls.app._server = None
        cls.app._rate_buckets = {}
        cls.app._reject_log = {}
        cls.app._penalty_until = {}
        cls.app._penalty_level = {}
        cls.app._api_token = None
        cls._old_port = app.DownloadManagerApp.EXTENSION_PORT
        app.DownloadManagerApp.EXTENSION_PORT = cls.port
        cls.app.EXTENSION_PORT = cls.port
        threading.Thread(target=cls.app._start_extension_listener, daemon=True).start()
        for _ in range(100):
            if cls.app._server is not None:
                break
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        import shutil
        try:
            cls.app._server.shutdown()
            cls.app._server.server_close()
        except Exception:
            pass
        app.DownloadManagerApp.EXTENSION_PORT = cls._old_port
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def call(self, path, headers=None):
        import json as _json
        import urllib.error
        import urllib.request
        url = "http://127.0.0.1:%d%s" % (self.port, path)
        req = urllib.request.Request(url, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, _json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, _json.loads(e.read().decode("utf-8"))

    def test_ping_from_a_web_page_is_rejected(self):
        code, body = self.call("/ping", {"Origin": "https://evil.example"})
        self.assertEqual(code, 403)
        self.assertFalse(body["ok"])
        code, body = self.call("/ping", {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(code, 403)

    def test_ping_from_local_or_extension_works_and_leaks_nothing(self):
        code, body = self.call("/ping")
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertNotIn("user", body)
        code, body = self.call("/ping", {"Origin": "chrome-extension://abcdefgh"})
        self.assertEqual(code, 200)

    def test_add_needs_the_paired_token(self):
        ext = {"Origin": "chrome-extension://abcdefgh"}
        # قبل الربط: التوكن بيتحفظ
        code, body = self.call("/check", dict(ext, **{"X-MiniIDM-Token": "tok-live"}))
        self.assertEqual(code, 200)
        self.assertEqual(self.app._api_token, "tok-live")
        # توكن غلط: مرفوض
        code, body = self.call("/check", dict(ext, **{"X-MiniIDM-Token": "tok-evil"}))
        self.assertEqual(code, 401)
        # من غير توكن: مرفوض
        code, body = self.call("/check", ext)
        self.assertEqual(code, 401)
        # التوكن الصح: مقبول
        code, body = self.call("/check", dict(ext, **{"X-MiniIDM-Token": "tok-live"}))
        self.assertEqual(code, 200)

    def test_show_is_not_open_to_web_pages(self):
        code, body = self.call("/show", {"Origin": "https://evil.example"})
        self.assertEqual(code, 403)

    def test_page_flood_does_not_break_the_extension(self):
        evil = {"Origin": "https://evil.example"}
        for _ in range(45):
            self.call("/ping", evil)
        code, body = self.call("/check",
                               {"Origin": "chrome-extension://abcdefgh",
                                "X-MiniIDM-Token": self.app._api_token or "tok-live"})
        self.assertEqual(code, 200, body)


