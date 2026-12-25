"""اختبارات حفظ الطابور واسترجاعه (3.14.3).

بتشتغل على نفس البدائل بتاعة test_core: من غير واجهة، وبملف حالة مؤقت.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from test_core import _FakeApp, app
except ImportError:                                    # python -m unittest tests.*
    from tests.test_core import _FakeApp, app


class _QueueApp(_FakeApp):
    """نسخة من البرنامج بملف حالة في مجلد مؤقت."""

    def __init__(self, state_path, save_path):
        super().__init__(save_path)
        self._state_path_value = state_path
        self._queue_lock = threading.Lock()
        self._job_counter = 0
        self._url_headers = {}
        self._active_job = None
        self._ui_refresh_pending = False
        self._state_lock = threading.Lock()
        self._queue_saved_at = 0.0
        self._queue_dirty = False
        self.queue_visible = True
        self._api_token = None

    def _state_path(self):
        return self._state_path_value

    def _refresh_queue_ui(self):
        pass

    def update_status(self, text, progress=None):
        pass

    def _set_job_status(self, job, template, **kw):
        app.DownloadManagerApp._set_job_status(self, job, template, **kw)


class TestQueuePersistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="miniidm-queue-")
        self.state = os.path.join(self.tmp, "state.json")
        self.app = _QueueApp(self.state, self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add(self, url, status="waiting", progress=0.0, title="", error=""):
        job = self.app._new_job(url)
        job["status"] = status
        job["progress"] = progress
        if title:
            job["title"] = title
        if error:
            job["error"] = error
        return job

    def _saved(self):
        with open(self.state, encoding="utf-8") as f:
            return json.load(f)

    # ---------- الحفظ ----------
    def test_queue_is_written_to_the_state_file(self):
        self._add("https://example.com/a.zip", progress=12.5, title="a.zip")
        self._add("https://example.com/b.mp4", status="paused")
        self.app._queue_changed(force=True)
        saved = self._saved()
        self.assertIn("queue", saved)
        self.assertEqual(len(saved["queue"]), 2)
        first = saved["queue"][0]
        self.assertEqual(first["url"], "https://example.com/a.zip")
        self.assertEqual(first["progress"], 12.5)
        self.assertEqual(first["title"], "a.zip")
        # الحقول اللي مش بتتحفظ (كائنات مش قابلة للتسلسل) مش موجودة
        self.assertNotIn("pause_event", first)

    def test_finished_and_removed_jobs_are_not_saved(self):
        self._add("https://example.com/keep.zip")
        done = self._add("https://example.com/done.zip", status="done", progress=100)
        gone = self._add("https://example.com/gone.zip")
        gone["removed"] = True
        self.app._queue_changed(force=True)
        urls = [j["url"] for j in self._saved()["queue"]]
        self.assertEqual(urls, ["https://example.com/keep.zip"])
        self.assertNotIn(done["url"], urls)

    def test_running_job_is_saved_as_waiting(self):
        self._add("https://example.com/run.zip", status="downloading", progress=40)
        self.app._queue_changed(force=True)
        self.assertEqual(self._saved()["queue"][0]["status"], "waiting")

    def test_rapid_updates_do_not_write_every_time(self):
        calls = {"n": 0}
        real = app._save_state_file

        def counting(state, path=None):
            calls["n"] += 1
            return real(state, path)

        app._save_state_file = counting
        try:
            for i in range(10):
                self.app._queue_changed()
        finally:
            app._save_state_file = real
        self.assertEqual(calls["n"], 1)      # حفظة واحدة في نافذة الـ2 ثانية
        self.assertTrue(self.app._queue_dirty)

    # ---------- الاسترجاع ----------
    def test_queue_comes_back_after_a_restart(self):
        self._add("https://example.com/one.zip", progress=30, title="one.zip")
        self._add("https://example.com/two.mp4", status="paused", progress=55)
        self._add("https://example.com/three.zip", status="failed", error="403")
        self.app._queue_changed(force=True)

        second = _QueueApp(self.state, self.tmp)
        restored = second._restore_queue(app._load_state_file(self.state))
        self.assertEqual(restored, 3)
        self.assertEqual([j["url"] for j in second.jobs],
                         ["https://example.com/one.zip",
                          "https://example.com/two.mp4",
                          "https://example.com/three.zip"])
        self.assertEqual([j["status"] for j in second.jobs],
                         ["waiting", "paused", "failed"])
        self.assertAlmostEqual(second.jobs[0]["progress"], 30.0)
        self.assertIn("403", second.jobs[2]["error"])
        # كل مهمة ليها حدث إيقاف جديد (الكائن القديم مش قابل للتسلسل)
        self.assertTrue(all(isinstance(j["pause_event"], threading.Event)
                            for j in second.jobs))

    def test_job_numbers_continue_after_restore(self):
        a = self._add("https://example.com/a.zip")
        b = self._add("https://example.com/b.zip")
        self.app._queue_changed(force=True)
        second = _QueueApp(self.state, self.tmp)
        second._restore_queue(app._load_state_file(self.state))
        new_job = second._new_job("https://example.com/c.zip")
        self.assertGreater(new_job["id"], max(a["id"], b["id"]))
        ids = [j["id"] for j in second.jobs]
        self.assertEqual(len(ids), len(set(ids)), "أرقام المهام لازم تكون فريدة")

    def test_missing_state_file_is_fine(self):
        self.assertEqual(self.app._restore_queue({}), 0)
        self.assertEqual(self.app.jobs, [])
        self.assertEqual(self.app._restore_queue(None), 0)

    def test_broken_state_file_is_fine(self):
        with open(self.state, "w", encoding="utf-8") as f:
            f.write("{not json at all")
        saved = app._load_state_file(self.state)
        self.assertEqual(saved, {})
        self.assertEqual(self.app._restore_queue(saved), 0)

    def test_corrupt_queue_entries_are_skipped_one_by_one(self):
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump({"queue": [
                {"url": "https://example.com/good.zip", "status": "waiting"},
                "مش قاموس",
                42,
                {"no_url": True},
                {"url": "ftp://example.com/x.zip"},          # بروتوكول غلط
                {"url": "https://example.com/bad_status.zip", "status": "???"},
                {"url": "https://example.com/bad_progress.zip",
                 "progress": "كتير", "attempts": "كمان"},
                {"url": "https://example.com/bad_headers.zip", "headers": ["x"]},
            ]}, f, ensure_ascii=False)
        saved = app._load_state_file(self.state)
        restored = self.app._restore_queue(saved)
        urls = [j["url"] for j in self.app.jobs]
        self.assertEqual(restored, 4)
        self.assertEqual(urls, ["https://example.com/good.zip",
                                "https://example.com/bad_status.zip",
                                "https://example.com/bad_progress.zip",
                                "https://example.com/bad_headers.zip"])
        # القيم الغريبة اتصلحت بدل ما توقع البرنامج
        self.assertEqual(self.app.jobs[1]["status"], "waiting")
        self.assertEqual(self.app.jobs[2]["progress"], 0.0)
        self.assertEqual(self.app.jobs[3]["headers"], {})

    def test_queue_is_capped(self):
        for i in range(app.QUEUE_MAX_SAVED + 15):
            self._add("https://example.com/f%03d.zip" % i)
        self.app._queue_changed(force=True)
        saved = self._saved()["queue"]
        self.assertEqual(len(saved), app.QUEUE_MAX_SAVED)
        # الأحدث هو اللي بيفضل
        self.assertTrue(saved[-1]["url"].endswith("f%03d.zip" % (app.QUEUE_MAX_SAVED + 14)))

    def test_state_write_is_atomic(self):
        """الكتابة بتمر بملف مؤقت: مفيش ملف نصه ناقص لو حصل انقطاع."""
        self.app._queue_changed(force=True)
        self.assertTrue(os.path.exists(self.state))
        self.assertFalse(os.path.exists(self.state + ".tmp"))
        with open(self.state, encoding="utf-8") as f:
            json.load(f)          # ملف سليم


if __name__ == "__main__":
    unittest.main()
