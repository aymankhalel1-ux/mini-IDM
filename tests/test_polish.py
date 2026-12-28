# -*- coding: utf-8 -*-
"""اختبارات دفعة التلميع: أيقونات الإضافة، دارك مود الـpopup، ونصوص الزراير.

مفيش شبكة ولا Tk هنا — بنقرا الملفات بس (زي ما CI بيعمل).
"""
import ast
import json
import os
import re
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from test_core import app
except ImportError:                                    # python -m unittest tests.*
    from tests.test_core import app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = os.path.join(ROOT, "extension")

# الإيموجي اللي Tk 8.6 على ويندوز بيرسمها مربعات (📋 📂 ⬇ ⏸ ▶ 🔄 🗑 🧹 🔽 🔼 ℹ️ ✅ ❌ 🌐).
# السهم «→» و«←» مش إيموجي، فمش داخلين في المدى ده.
EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF"
    "\u2100-\u214F"
    "\u2300-\u23FF"
    "\u25A0-\u25FF"
    "\u2600-\u27BF"
    "\u2B00-\u2BFF"
    "\uFE0F"
    "]"
)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _png_size(path):
    """مقاس الـPNG من رأس الـIHDR — من غير أي مكتبة صور."""
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise AssertionError("مش PNG: %s" % path)
    return struct.unpack(">II", head[16:24])


class TestUiTextsHaveNoEmoji(unittest.TestCase):
    """البرنامج (Tk) لازم يكون من غير إيموجي في أي نص واجهة."""

    def _strings(self):
        tree = ast.parse(_read(os.path.join(ROOT, "downloader.py")))
        skip = set()
        # الـdocstrings مش نصوص واجهة
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                body = node.body
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)):
                    skip.add(id(body[0].value))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in skip):
                yield node.lineno, node.value

    def test_no_emoji_in_any_ui_string(self):
        found = [(line, text) for line, text in self._strings() if EMOJI.search(text)]
        self.assertEqual(found, [], "إيموجي في نصوص البرنامج: %r" % (found,))

    def test_no_emoji_in_the_translation_values(self):
        found = [(key, value) for key, value in app._AR_EN.items()
                 if EMOJI.search(key) or EMOJI.search(value)]
        self.assertEqual(found, [], "إيموجي في جدول الترجمة: %r" % (found,))

    def test_button_and_menu_texts_are_plain_arabic(self):
        labels = ("لصق", "فتح المجلد", "بدء التحميل", "إيقاف مؤقت", "متابعة",
                  "إعادة المحاولة", "حذف", "مسح المكتمل", "تصغير القائمة",
                  "تكبير القائمة", "عن البرنامج", "تحميل", "قناة تجريبية")
        for label in labels:
            self.assertIn(label, app._AR_EN)
            self.assertTrue(app._AR_EN[label].strip())

    def test_queue_toggle_still_says_what_it_does(self):
        """الزراير المقلوبة (تصغير/تكبير) لازم تفضل مفهومة بعد شيل الإيموجي."""
        old = app._LANG
        try:
            app._LANG = "en"
            self.assertEqual(app._t("تصغير القائمة"), "Hide queue")
            self.assertEqual(app._t("تكبير القائمة"), "Show queue")
            app._LANG = "ar"
            self.assertEqual(app._t("تصغير القائمة"), "تصغير القائمة")
            self.assertEqual(app._t("تكبير القائمة"), "تكبير القائمة")
        finally:
            app._LANG = old


class TestExtensionIcons(unittest.TestCase):
    """أيقونات 16 و32 لازم تكون موجودة ومربوطة في المانيفست."""

    def setUp(self):
        self.manifest = json.loads(_read(os.path.join(EXT, "manifest.json")))

    def test_icons_16_and_32_are_declared(self):
        icons = self.manifest.get("icons") or {}
        self.assertEqual(icons.get("16"), "icons/icon-16.png")
        self.assertEqual(icons.get("32"), "icons/icon-32.png")

    def test_action_default_icon_has_16_and_32(self):
        action = self.manifest.get("action") or {}
        default_icon = action.get("default_icon") or {}
        self.assertEqual(default_icon.get("16"), "icons/icon-16.png")
        self.assertEqual(default_icon.get("32"), "icons/icon-32.png")

    def test_declared_icons_exist_with_the_right_size(self):
        paths = {}
        paths.update(self.manifest.get("icons") or {})
        paths.update((self.manifest.get("action") or {}).get("default_icon") or {})
        for size, rel in paths.items():
            full = os.path.join(EXT, rel)
            self.assertTrue(os.path.isfile(full), full)
            self.assertEqual(_png_size(full), (int(size), int(size)), rel)

    def test_manifest_is_still_manifest_v3(self):
        self.assertEqual(self.manifest.get("manifest_version"), 3)
        self.assertEqual(self.manifest.get("action", {}).get("default_popup"), "popup.html")


class TestPopupDarkMode(unittest.TestCase):
    """دارك مود للـpopup عن طريق prefers-color-scheme، والوضع العادي زي ما هو."""

    def setUp(self):
        self.html = _read(os.path.join(EXT, "popup.html"))

    def _dark_block(self):
        match = re.search(r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{(.*?)\n  \}",
                          self.html, re.S)
        self.assertIsNotNone(match, "مفيش بلوك دارك مود")
        return match.group(1)

    def test_dark_block_exists(self):
        self.assertIn("prefers-color-scheme: dark", self.html)

    def test_dark_block_sets_a_dark_background_and_light_text(self):
        block = self._dark_block()
        self.assertIn("body", block)
        self.assertRegex(block, r"background:\s*#2[0-9a-fA-F]{5}")
        self.assertRegex(block, r"color:\s*#e[0-9a-fA-F]{5}")

    def test_dark_block_restyles_the_buttons_and_the_note(self):
        block = self._dark_block()
        for selector in ("#dl", "#inject", ".note", "#status"):
            self.assertIn(selector, block)

    def test_light_mode_is_unchanged(self):
        light = self.html.split("prefers-color-scheme")[0]
        self.assertIn("background: #1a73e8", light)      # الزرار الأساسي
        self.assertIn("background: #f1f3f4", light)      # الزرار التاني
        self.assertIn("color: #555", light)              # سطر الملاحظة

    def test_status_colors_are_classes_so_dark_mode_can_override_them(self):
        self.assertIn("#status.ok", self.html)
        self.assertIn("#status.bad", self.html)
        self.assertIn("#status.warn", self.html)
        js = _read(os.path.join(EXT, "popup.js"))
        self.assertIn("statusEl.className", js)
        # مفيش لون ثابت من الـJS: اللون كله من الـCSS
        self.assertNotIn("style.color", js)


if __name__ == "__main__":
    unittest.main()
