import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.parse
import urllib.request
from tkinter import ttk, filedialog, messagebox
from concurrent.futures import ThreadPoolExecutor
import requests

# ===== yt-dlp: نسخة قابلة للتحديث في مكانها =====
# yt-dlp بيتحدّث كل شوية (يوتيوب بيتغيّر)، والنسخة اللي جوه الـexe مش بتتغير.
# فبنحتفظ بنسخة محدّثة في مجلد المستخدم، ولو موجودة بنحمّلها قبل النسخة المضمّنة.
# ده بيشتغل في وضع المصدر وفي الـexe (PyInstaller) لأننا بنسجّل الموديول في
# sys.modules قبل الاستيراد العادي.


def _ytdlp_update_dir():
    """مجلد نسخة yt-dlp المحدّثة (جواه مجلد yt_dlp)."""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"),
                                                          ".local", "share")
    return os.path.join(base, "MiniIDM", "ytdlp")


def _ytdlp_package_dir():
    return os.path.join(_ytdlp_update_dir(), "yt_dlp")


def _load_updated_ytdlp():
    """بيحمّل النسخة المحدّثة لو موجودة. بيرجع None لو مفيش أو لو بايظة."""
    pkg = _ytdlp_package_dir()
    init = os.path.join(pkg, "__init__.py")
    if not os.path.isfile(init):
        return None
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "yt_dlp", init, submodule_search_locations=[pkg])
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        sys.modules["yt_dlp"] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:
            sys.modules.pop("yt_dlp", None)
            return None
        return mod
    except Exception:
        sys.modules.pop("yt_dlp", None)
        return None


yt_dlp = _load_updated_ytdlp()
if yt_dlp is None:
    import yt_dlp

# curl_cffi اختياري: بيدّي بصمة TLS/HTTP2 بتاعة متصفح حقيقي، فبيفتح مواقع
# بتحمي نفسها بفحص بصمة (Cloudflare وغيره) وبتضرب 403 لـ requests العادي.
# لو مش متثبت، البرنامج بيشتغل عادي بـ requests و UA محايد (شوف NEUTRAL_UA).
try:
    from curl_cffi import requests as _cffi_requests
except Exception:      # مش متثبت، أو إصدار مش متوافق
    _cffi_requests = None

# أخطاء الشبكة من المحركين — بنصطادها في نفس المكان
NETWORK_ERRORS = (requests.exceptions.RequestException, OSError)
if _cffi_requests is not None:
    try:
        NETWORK_ERRORS = NETWORK_ERRORS + (_cffi_requests.exceptions.RequestException,)
    except Exception:
        pass


# ================= تحديث yt-dlp =================
YTDLP_PYPI_JSON = "https://pypi.org/pypi/yt-dlp/json"
YTDLP_GH_LATEST = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
YTDLP_CHECK_INTERVAL = 12 * 3600     # نفحص مرتين في اليوم بالكتير
YTDLP_IDLE_WAIT = 900                # نستنى التحميل الحالي يخلص (15 دقيقة)


def _version_tuple(text):
    """'2026.10.21' → (2026, 10, 21) عشان نقدر نقارن."""
    try:
        parts = re.findall(r"\d+", str(text or ""))
        return tuple(int(p) for p in parts[:4]) or (0,)
    except Exception:
        return (0,)


def _ytdlp_current_version():
    """إصدار yt-dlp الشغال دلوقتي (المحدّث لو موجود، وإلا المضمّن)."""
    for getter in (lambda: yt_dlp.version.__version__,
                   lambda: yt_dlp.__version__,
                   lambda: getattr(yt_dlp, "version_info", None) and
                   ".".join(str(x) for x in yt_dlp.version_info)):
        try:
            value = getter()
            if value:
                return str(value)
        except Exception:
            continue
    return ""


def _needs_update(current, latest):
    """هل في إصدار أحدث من اللي شغال؟"""
    latest_t = _version_tuple(latest)
    if latest_t == (0,):
        return False
    return latest_t > _version_tuple(current)


def _python_satisfies(requires_python):
    """هل نسخة بايثون الحالية بتحقق شرط الـwheel؟ (شرط ناقص أو غريب = نسمح)."""
    spec = str(requires_python or "").strip()
    if not spec:
        return True
    try:
        current = tuple(int(x) for x in sys.version_info[:3])
    except Exception:
        return True
    for clause in spec.split(","):
        clause = clause.strip()
        m = re.match(r"(>=|<=|==|!=|>|<|~=)\s*(\d+(?:\.\d+)*)", clause)
        if not m:
            continue
        op, raw = m.group(1), m.group(2)
        want = tuple(int(x) for x in raw.split("."))
        cur = current[:len(want)]
        try:
            if op == ">=" and not cur >= want:
                return False
            if op == ">" and not cur > want:
                return False
            if op == "<=" and not cur <= want:
                return False
            if op == "<" and not cur < want:
                return False
            if op == "==" and not cur == want:
                return False
            if op == "!=" and cur == want:
                return False
            if op == "~=" and not (cur >= want and current[:len(want) - 1] == want[:len(want) - 1]):
                return False
        except TypeError:
            continue
    return True


def _ytdlp_package_imports(pkg_dir):
    """يتأكد إن النسخة الجديدة بتتحمّل فعلًا قبل ما نحلّها محل القديمة.
    في الوضع المجمّد (exe) بنتخطاه لأن sys.executable هو البرنامج نفسه."""
    init = os.path.join(pkg_dir, "__init__.py")
    if not os.path.isfile(init):
        return False
    if getattr(sys, "frozen", False):
        return True         # مش قادرين نجرّب في عملية منفصلة جوه الـexe
    code = (
        "import importlib.util,sys;"
        "spec=importlib.util.spec_from_file_location('yt_dlp', %r, "
        "submodule_search_locations=[%r]);"
        "m=importlib.util.module_from_spec(spec);"
        "sys.modules['yt_dlp']=m;"
        "spec.loader.exec_module(m)"
    ) % (init, pkg_dir)
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           timeout=90)
        return r.returncode == 0
    except Exception:
        return False


def _ytdlp_release_info(timeout=20, http=None):
    """أحدث إصدار من PyPI (وبعده GitHub لو PyPI فشل).
    بيرجع {"version": ..., "wheel_url": ..., "source": ...} أو {} لو الشبكة مش متاحة."""
    getter = http or (lambda url: requests.get(
        url, timeout=timeout,
        headers={"User-Agent": NEUTRAL_UA, "Accept": "application/json"}))
    try:
        data = json.loads(getter(YTDLP_PYPI_JSON).content.decode("utf-8", "replace"))
        version = str((data.get("info") or {}).get("version") or "").strip()
        wheel = ""
        for item in (data.get("urls") or []):
            name = str(item.get("filename") or "")
            if name.endswith("py3-none-any.whl"):
                wheel = str(item.get("url") or "")
                break
        if version:
            return {"version": version, "wheel_url": wheel, "source": "pypi",
                    "requires_python": str((data.get("info") or {}).get("requires_python") or "")}
    except Exception:
        pass
    try:
        data = json.loads(getter(YTDLP_GH_LATEST).content.decode("utf-8", "replace"))
        tag = str(data.get("tag_name") or "").strip().lstrip("v")
        wheel = ""
        for asset in (data.get("assets") or []):
            name = str(asset.get("name") or "")
            if name.endswith(".whl") and "py3-none-any" in name:
                wheel = str(asset.get("browser_download_url") or "")
                break
        if tag:
            return {"version": tag, "wheel_url": wheel, "source": "github"}
    except Exception:
        pass
    return {}


def _download_ytdlp_wheel(url, dest_path, timeout=60, http=None):
    """ينزّل ملف الـwheel. بيرجع (True, "") أو (False, كود سبب)."""
    if not url:
        return False, "nolink"
    getter = http or (lambda u: requests.get(
        u, stream=True, timeout=timeout, headers={"User-Agent": NEUTRAL_UA}))
    resp = None
    try:
        resp = getter(url)
        try:
            code = int(getattr(resp, "status_code", 200) or 200)
        except (TypeError, ValueError):
            code = 200
        if code >= 400:
            return False, "http"
        with open(dest_path, "wb") as f:
            chunks = getattr(resp, "iter_content", None)
            if callable(chunks):
                for chunk in chunks(chunk_size=262144):
                    if chunk:
                        f.write(chunk)
            else:
                f.write(resp.content or b"")
        return True, ""
    except Exception:
        return False, "network"
    finally:
        try:
            if resp is not None:
                resp.close()
        except Exception:
            pass


def _install_ytdlp_wheel(wheel_path, target_dir):
    """يفكّ مجلد yt_dlp من الـwheel ويحطه في target_dir بشكل ذرّي.
    بيرجع (True, "") أو (False, كود سبب): corrupt / nopkg / permission / copy."""
    import zipfile
    tmp_root = tempfile.mkdtemp(prefix="miniidm-ytdlp-")
    try:
        try:
            with zipfile.ZipFile(wheel_path) as z:
                root = os.path.abspath(tmp_root)
                for info in z.infolist():
                    name = info.filename.replace("\\", "/")
                    if not name.startswith("yt_dlp/"):
                        continue        # ملفات الـwheel التانية (dist-info) مش محتاجينها
                    target = os.path.abspath(os.path.join(tmp_root, name))
                    if not target.startswith(root + os.sep):
                        continue        # zip slip: مسار بيخرج برّه المجلد
                    if name.endswith("/"):
                        os.makedirs(target, exist_ok=True)
                        continue
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with z.open(info) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
        except Exception:
            return False, "corrupt"
        pkg_src = os.path.join(tmp_root, "yt_dlp")
        if not os.path.isfile(os.path.join(pkg_src, "__init__.py")):
            return False, "nopkg"
        # النسخة الجديدة لازم تتحمّل فعلًا، وإلا منحلّهاش محل الشغالة
        if not _ytdlp_package_imports(pkg_src):
            return False, "incompatible"
        # إذن الكتابة؟
        try:
            os.makedirs(target_dir, exist_ok=True)
            probe = os.path.join(target_dir, ".write-test")
            with open(probe, "w") as f:
                f.write("x")
            os.remove(probe)
        except Exception:
            return False, "permission"
        dest = os.path.join(target_dir, "yt_dlp")
        backup = dest + ".old"
        try:
            if os.path.isdir(backup):
                shutil.rmtree(backup, ignore_errors=True)
            if os.path.isdir(dest):
                os.rename(dest, backup)
            shutil.copytree(pkg_src, dest)
            shutil.rmtree(backup, ignore_errors=True)
            return True, ""
        except Exception:
            # فشل النقل: نرجّع النسخة القديمة بدل ما نسيب البرنامج من غير yt_dlp
            try:
                if os.path.isdir(backup) and not os.path.isdir(dest):
                    os.rename(backup, dest)
            except Exception:
                pass
            return False, "copy"
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def _write_ytdlp_marker(version):
    """علامة بالإصدار اللي اتركّب (بيتقرا في الواجهة عشان نقول للمستخدم)."""
    try:
        os.makedirs(_ytdlp_update_dir(), exist_ok=True)
        with open(os.path.join(_ytdlp_update_dir(), "installed.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"version": str(version), "at": int(time.time())}, f)
        return True
    except Exception:
        return False


def _read_ytdlp_marker():
    try:
        with open(os.path.join(_ytdlp_update_dir(), "installed.json"),
                  encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# ================= تحديث البرنامج نفسه =================
# البرنامج بيسأل GitHub releases (من غير توكن) عن أحدث إصدار، بينزّل الـSetup،
# وبيتأكد من الـsha256 قبل أي تشغيل. القواعد اللي مش بتتغيّر:
#   - مفيش هاش مطابق = مفيش تشغيل خالص.
#   - لينك مش https أو من مضيف مش معروف = مرفوض (وكذلك بعد أي redirect).
#   - إصدار أقدم من الشغال = مرفوض (مافيش downgrade).
APP_REPO = "aymankhalel1-ux/mini-IDM"
APP_RELEASES_API = "https://api.github.com/repos/" + APP_REPO + "/releases?per_page=30"
APP_RELEASE_PAGE = "https://github.com/" + APP_REPO + "/releases/latest"
APP_UPDATE_INTERVAL = 24 * 3600      # فحص مرة كل يوم
APP_UPDATE_IDLE_WAIT = 900           # نستنى التحميل الحالي يخلص (15 دقيقة)
APP_UPDATE_MAX_BYTES = 300 * 1024 * 1024
APP_UPDATE_HOSTS = (
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
)
APP_UPDATE_APPLY_FLAG = "--apply-update"   # نسخة مساعدة بتشغّل المثبّت بعد القفل
APP_UPDATE_APPLY_DELAY = 2                  # ثواني نستناها لحد ما البرنامج يقفل
_HEX64 = re.compile(r"[0-9a-fA-F]{64}")


def _version_key(text):
    """'3.14.3' → (3, 14, 3, 0). بنكمّل لأربع خانات عشان 3.14 = 3.14.0."""
    parts = [int(n) for n in re.findall(r"\d+", str(text or ""))[:4]]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts)


def _compare_versions(a, b):
    """1 لو a أحدث من b، -1 لو a أقدم، 0 لو نفس الإصدار."""
    ka, kb = _version_key(a), _version_key(b)
    if ka > kb:
        return 1
    if ka < kb:
        return -1
    return 0


def _safe_update_url(url):
    """لينك التحديث لازم https ومضيف معروف (GitHub). بيرجع True/False."""
    try:
        parts = urllib.parse.urlsplit(str(url or "").strip())
    except Exception:
        return False
    if parts.scheme.lower() != "https":
        return False
    if parts.username or parts.password:
        return False
    try:
        port = parts.port
    except ValueError:
        return False
    if port not in (None, 443):
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        return False
    for allowed in APP_UPDATE_HOSTS:
        if host == allowed or host.endswith("." + allowed):
            return True
    return False


def _parse_checksums(text, filename=""):
    """بيطلع الـsha256 من نص ملف checksums أو من notes الإصدار.

    بيفهم: '<hash>  <name>' و 'SHA256 (name) = <hash>' و 'sha256: <hash>'.
    لو الاسم مطلوب ومش مكتوب جانب أي هاش، بناخد الهاش الوحيد في النص بس؛
    لو فيه أكتر من هاش من غير أسماء بنرفض (مافيش تخمين)."""
    body = str(text or "")
    if not body:
        return ""
    base = os.path.basename(str(filename or "")).strip().lower()
    named, loose = [], []
    for line in body.splitlines():
        found = _HEX64.findall(line)
        if not found:
            continue
        low = line.lower()
        for value in found:
            loose.append(value.lower())
            if base and base in low:
                named.append(value.lower())
    if named:
        return named[0]
    if len(set(loose)) == 1:
        return loose[0]
    return ""


def _http_get_text(url, timeout=20, http=None, limit=65536):
    """بيقرا ملف نصي صغير (checksums) من لينك آمن. بيرجع "" لو فشل."""
    if not _safe_update_url(url):
        return ""
    getter = http or (lambda u: requests.get(
        u, timeout=timeout, headers={"User-Agent": NEUTRAL_UA}))
    resp = None
    try:
        resp = getter(url)
        try:
            code = int(getattr(resp, "status_code", 200) or 200)
        except (TypeError, ValueError):
            code = 200
        if code >= 400:
            return ""
        if not _safe_update_url(getattr(resp, "url", url) or url):
            return ""
        return (resp.content or b"")[:limit].decode("utf-8", "replace")
    except Exception:
        return ""
    finally:
        try:
            if resp is not None:
                resp.close()
        except Exception:
            pass


def _pick_setup_asset(assets, version=""):
    """ملف المثبّت من أصول الإصدار (MiniIDM-Setup-3.14.4.exe وأمثاله)."""
    best, best_score = {}, -1
    for asset in (assets or []):
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        low = name.lower()
        if not low.endswith(".exe"):
            continue
        if "setup" not in low and "installer" not in low:
            continue
        url = str(asset.get("browser_download_url") or "")
        if not _safe_update_url(url):
            continue
        score = 1
        if low.startswith("miniidm"):
            score += 1
        if version and str(version).lower() in low:
            score += 2
        if score > best_score:
            best, best_score = asset, score
    return best


def _asset_sha256(asset, release=None, timeout=20, http=None):
    """هاش الـsha256 للملف: من digest في الـAPI، أو من ملف checksums، أو من الـnotes."""
    digest = str((asset or {}).get("digest") or "").strip().lower()
    if digest.startswith("sha256:"):
        value = digest.split(":", 1)[1].strip()
        if _HEX64.fullmatch(value):
            return value
    name = os.path.basename(str((asset or {}).get("name") or ""))
    for other in ((release or {}).get("assets") or []):
        if not isinstance(other, dict):
            continue
        oname = str(other.get("name") or "")
        if not oname or oname == name:
            continue
        low = oname.lower()
        if "sha256" not in low and "checksum" not in low:
            continue
        text = _http_get_text(str(other.get("browser_download_url") or ""),
                              timeout=timeout, http=http)
        value = _parse_checksums(text, name)
        if value:
            return value
    return _parse_checksums(str((release or {}).get("notes") or ""), name)


def _pick_release(releases, current, allow_prerelease=False):
    """أحدث إصدار مناسب من قايمة GitHub (بيتخطى المسودات).

    سياسة القناة:
      - فيه إصدارات مستقرة (مش معلّمة «prerelease») والقناة التجريبية مقفولة:
        بنختار أعلى إصدار مستقر بس، حتى لو فيه prerelease أعلى منه.
      - كل الإصدارات المعلّمة prerelease (المشروع بينشر إصداراته كلها كده):
        بنرجع لأعلى prerelease، وإلا التحديث هيتعطّل خالص.
      - allow_prerelease=True (المستخدم فعّل «قناة تجريبية»): الأعلى من
        الاتنين، مستقر أو prerelease.

    بيرجع {} لو مفيش أحدث، أو لو اللي على GitHub أقدم/مساوي (حماية downgrade)."""
    stable, every = [], []
    for rel in (releases or []):
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "").strip()
        version = tag.lstrip("vV").strip()
        if not re.search(r"\d", version):
            continue
        every.append((version, rel))
        if not rel.get("prerelease"):
            stable.append((version, rel))
    if not every:
        return {}
    # القناة التجريبية أو مفيش مستقر خالص → الكل مسموح؛ غير كده المستقر بس
    pool = every if (allow_prerelease or not stable) else stable
    version, best = max(pool, key=lambda item: _version_key(item[0]))
    if _compare_versions(version, current) <= 0:
        return {}
    is_pre = bool(best.get("prerelease"))
    return {
        "version": version,
        "tag": str(best.get("tag_name") or ""),
        "prerelease": is_pre,
        "channel": "prerelease" if is_pre else "stable",
        "notes": str(best.get("body") or ""),
        "page": str(best.get("html_url") or APP_RELEASE_PAGE),
        "assets": best.get("assets") or [],
        "published_at": str(best.get("published_at") or ""),
    }


def _app_releases(timeout=20, http=None):
    """قايمة إصدارات GitHub (من غير توكن). [] لو الشبكة مش متاحة."""
    getter = http or (lambda u: requests.get(
        u, timeout=timeout,
        headers={"User-Agent": NEUTRAL_UA, "Accept": "application/vnd.github+json"}))
    resp = None
    try:
        resp = getter(APP_RELEASES_API)
        try:
            code = int(getattr(resp, "status_code", 200) or 200)
        except (TypeError, ValueError):
            code = 200
        if code >= 400:
            return []
        data = json.loads((resp.content or b"").decode("utf-8", "replace"))
        return data if isinstance(data, list) else []
    except Exception:
        return []
    finally:
        try:
            if resp is not None:
                resp.close()
        except Exception:
            pass


def _download_installer(url, dest_path, expected_sha, timeout=60, http=None,
                        max_bytes=APP_UPDATE_MAX_BYTES):
    """بينزّل المثبّت ويحسب الهاش وهو بينزل، وما بيحفظش الملف إلا لو مطابق.

    بيرجع (True, "") أو (False, سبب): badurl / nohash / network / http /
    toobig / empty / hash."""
    if not _safe_update_url(url):
        return False, "badurl"
    expected = str(expected_sha or "").strip().lower()
    if not _HEX64.fullmatch(expected):
        return False, "nohash"
    part = str(dest_path) + ".part"
    digest = hashlib.sha256()
    total = 0
    resp = None
    getter = http or (lambda u: requests.get(
        u, stream=True, timeout=timeout, allow_redirects=True,
        headers={"User-Agent": NEUTRAL_UA}))
    try:
        resp = getter(url)
        # الـredirect ممكن يودّينا مكان تاني — لازم يفضل https ومضيف معروف
        if not _safe_update_url(getattr(resp, "url", url) or url):
            return False, "badurl"
        try:
            code = int(getattr(resp, "status_code", 200) or 200)
        except (TypeError, ValueError):
            code = 200
        if code >= 400:
            return False, "http"
        with open(part, "wb") as f:
            chunks = getattr(resp, "iter_content", None)
            if callable(chunks):
                for chunk in chunks(chunk_size=262144):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        return False, "toobig"
                    digest.update(chunk)
                    f.write(chunk)
            else:
                data = resp.content or b""
                total = len(data)
                if total > max_bytes:
                    return False, "toobig"
                digest.update(data)
                f.write(data)
        if total <= 0:
            return False, "empty"
        if not hmac.compare_digest(digest.hexdigest(), expected):
            return False, "hash"
        os.replace(part, dest_path)
        return True, ""
    except Exception:
        return False, "network"
    finally:
        try:
            if resp is not None:
                resp.close()
        except Exception:
            pass
        try:
            if os.path.exists(part):
                os.remove(part)
        except OSError:
            pass


def _installer_flags(path):
    """أعلام التثبيت الصامت حسب نوع المثبّت.

    الملف اللي بينزل فعلًا (MiniIDM-Setup) معمول بـ NSIS، وفي المشروع كمان
    installer.iss لـ Inno Setup — والـ Inno مش بيفهم /S (ده بتاع NSIS). عشان
    كده بنقرا نوع المثبّت من جوه الملف نفسه ونبعت الأعلام الصح، وإلا التثبيت
    هيطلع بشاشاته بدل ما يبقى صامت."""
    inno, nsis = b"Inno Setup", b"Nullsoft"
    hit_inno = hit_nsis = False
    try:
        with open(path, "rb") as f:
            tail = b""
            while True:
                chunk = f.read(4 * 1024 * 1024)
                if not chunk:
                    break
                window = tail + chunk
                hit_inno = hit_inno or inno in window
                hit_nsis = hit_nsis or nsis in window
                if hit_inno or hit_nsis:
                    break
                tail = window[-16:]
    except Exception:
        hit_inno = hit_nsis = False
    if hit_inno:
        return ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]
    return ["/S"]


def _run_installer(path, flags=None, spawn=None):
    """يشغّل المثبّت (بعد التحقق من الهاش بس). بيرجع (True, "") أو (False, سبب):
    missing / run."""
    if not path or not os.path.isfile(path):
        return False, "missing"
    args = [path] + list(flags if flags is not None else _installer_flags(path))
    runner = spawn or subprocess.Popen
    try:
        runner(args, close_fds=True)
        return True, ""
    except Exception:
        return False, "run"


def _spawn_installer_helper(installer_path, flags=None, spawn=None):
    """بيشغّل نسخة من البرنامج نفسه تستنى لحد ما يقفل وتشغّل المثبّت.

    المثبّت ما يقدرش يستبدل ملف الـexe وهو شغال، فالقفل لازم يحصل الأول."""
    runner = spawn or subprocess.Popen
    try:
        runner([sys.executable, APP_UPDATE_APPLY_FLAG, str(installer_path)]
               + list(flags or []), close_fds=True)
        return True
    except Exception:
        return False


def _apply_update_from_args(argv, spawn=None, delay=None):
    """نسخة مساعدة: بتستنى ثانيتين وتشغّل المثبّت. مفيش واجهة هنا.

    بترجع True لو العملية كانت نسخة تحديث (خلصت وخلاص)، وFalse لو مش كده."""
    args = [str(a) for a in (argv or [])]
    low = [a.lower() for a in args]
    if APP_UPDATE_APPLY_FLAG not in low:
        return False
    rest = args[low.index(APP_UPDATE_APPLY_FLAG) + 1:]
    if not rest:
        return True
    try:
        time.sleep(APP_UPDATE_APPLY_DELAY if delay is None else delay)
    except Exception:
        pass
    runner = spawn or subprocess.Popen
    try:
        runner([rest[0]] + rest[1:], close_fds=True)
    except Exception:
        pass
    return True


def _app_update_marker_path():
    """ملف صغير بيتكتب بعد تشغيل المثبّت، عشان «تم التثبيت» تتقال بعد الفتح."""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"),
                                                          ".local", "share")
    return os.path.join(base, "MiniIDM", "app-update.json")


def _write_app_update_marker(version):
    try:
        path = _app_update_marker_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": str(version), "at": int(time.time())}, f)
        return True
    except Exception:
        return False


def _read_app_update_marker():
    try:
        with open(_app_update_marker_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _clear_app_update_marker():
    try:
        os.remove(_app_update_marker_path())
        return True
    except Exception:
        return False


# ================= اللغة: عربي / إنجليزي =================
# جدول ترجمة واحد: المفتاح هو النص العربي بالحرف زي ما هو مكتوب في الكود،
# والقيمة هي النص الإنجليزي. النص العربي نفسه ما بيتغيّرش خالص، فالنسخة
# العربية بتفضل زي ما هي. القوالب اللي فيها {اسم} بتتملا بعد الترجمة.
# أي نص مش موجود في الجدول بيرجع عربي زي ما هو — مش بيرمي خطأ.
_LANGS = ("ar", "en")
_LANG = "ar"        # اللغة الحالية — بتتقرأ من ملف الحالة قبل بناء الواجهة

_AR_EN = {
    # --- أسماء مجلدات التصنيف: دي أسماء على القرص مش على الشاشة، فبتفضل عربي
    #     في اللغتين عشان نفس الملف ما ينزلش في مجلدين حسب لغة الواجهة ---
    "فيديو": "فيديو",
    "صوت": "صوت",
    "مضغوط": "مضغوط",
    "برامج": "برامج",
    "مستندات": "مستندات",
    "صور": "صور",
    "ملفات أخرى": "ملفات أخرى",

    # --- اسم النافذة وأيقونة جنب الساعة ---
    "مدير التحميلات": "Download Manager",
    "فتح Mini IDM": "Open Mini IDM",
    "خروج نهائي": "Exit",

    # --- شريط القوائم ---
    "الملف": "File",
    "العربية": "العربية",
    "تنزيل ffmpeg (للدمج)": "Download ffmpeg (for merging)",
    "فتح مجلد إضافة المتصفح (كروم/إيدج)": "Open browser extension folder (Chrome/Edge)",
    "تصغير (يفضل شغال في الخلفية)": "Minimize (keeps running in the background)",
    "حد السرعة": "Speed limit",
    "بلا حد": "No limit",
    "1 ميجا/ث": "1 MB/s",
    "2 ميجا/ث": "2 MB/s",
    "5 ميجا/ث": "5 MB/s",
    "10 ميجا/ث": "10 MB/s",
    "ترتيب التحميلات في مجلدات (فيديو/مضغوط/...)":
        "Sort downloads into folders (video/archive/...)",
    "مراقبة الحافظة (تلتقط الرابط لوحدها)": "Watch the clipboard (picks up the link)",

    # --- النافذة الرئيسية ---
    "رابط التحميل (فيديو أو ملف مباشر)": "Download link (video or direct file)",
    "جلب الجودات": "Get qualities",
    "لصق": "Paste",
    "الجودة (للفيديو):": "Quality (for video):",
    "اختر الجودة بعد جلبها (أو اتركه للروابط المباشرة)":
        "Pick a quality after fetching it (or leave it for direct links)",
    "عدد الأجزاء:": "Parts:",
    "مسار الحفظ:": "Save folder:",
    "تغيير المسار": "Change folder",
    "فتح المجلد": "Open folder",
    "حالة التحميل": "Download status",
    "جاهز للتحميل": "Ready to download",
    "بدء التحميل": "Start download",
    "إيقاف مؤقت": "Pause",
    "متابعة": "Resume",
    "إعادة المحاولة": "Retry",
    "حذف": "Delete",
    "مسح المكتمل": "Clear finished",
    "قائمة التحميلات": "Download queue",
    "تصغير القائمة": "Hide queue",
    "تكبير القائمة": "Show queue",
    "الرابط / الاسم": "Link / Name",
    "الحالة": "Status",
    "النسبة": "Percent",
    "المطوّر: أيمن خليل — aymankhalel@hotmail.com":
        "Developer: Ayman Khalil - aymankhalel@hotmail.com",

    # --- نافذة عن البرنامج ---
    "عن البرنامج": "About",
    "Mini IDM — مدير التحميلات\nالإصدار 1.0\n\nالمطوّر: أيمن خليل\n"
    "البريد الإلكتروني:\naymankhalel@hotmail.com\naymankhalel1@gmail.com\n\n":
        "Mini IDM - Download Manager\nVersion 1.0\n\nDeveloper: Ayman Khalil\n"
        "Email:\naymankhalel@hotmail.com\naymankhalel1@gmail.com\n\n",
    "إضافة المتصفح: شغالة (افتح أي فيديو ودوس زرار التحميل)":
        "Browser extension: running (open any video and click the download button)",
    "إضافة المتصفح: مش شغالة (المنفذ مشغول)":
        "Browser extension: not running (the port is busy)",

    # --- عناوين الرسائل ---
    "تنبيه": "Warning",
    "خطأ": "Error",
    "معلومة": "Info",

    # --- سطر الحالة ---
    "ترتيب المجلدات: {state}": "Folder sorting: {state}",
    "مراقبة الحافظة: {state}": "Clipboard watch: {state}",
    "شغال": "on",
    "مقفول": "off",
    "شغالة": "on",
    "مقفولة": "off",
    "رابط جديد في الحافظة — دوس «جلب الجودات»":
        'New link in the clipboard - click "Get qualities"',
    "جاري جلب الجودات المتاحة...": "Fetching the available qualities...",
    "تم جلب الجودات للفيديو: {title}...": "Fetched the qualities for: {title}...",
    "فشل في جلب الجودات": "Could not fetch the qualities",
    "تمت الإضافة إلى الطابور": "Added to the queue",
    "تمت الإضافة إلى الطابور: {label}": "Added to the queue: {label}",
    "تم حذف التحميل من القايمة": "Download removed from the queue",
    "تم مسح {n} من التحميلات المكتملة": "Cleared {n} finished downloads",
    "مفيش تحميلات مكتملة أو فاشلة عشان تتمسح": "No finished or failed downloads to clear",
    "مفيش تحميل شغال دلوقتي عشان يتوقف": "No download is running to pause",
    "جاري إيقاف التحميل...": "Pausing the download...",
    "التحميل ده مش شغال دلوقتي": "This download is not running right now",
    "مفيش تحميل متوقف عشان يكمّل": "No paused download to resume",
    "حدد التحميل من القايمة الأول وبعدين دوس حذف":
        "Select a download in the queue first, then click Delete",
    "بلا حد للسرعة": "No speed limit",
    "أقصى سرعة: {mb} ميجا/ث": "Max speed: {mb} MB/s",
    "عدد أجزاء التحميل: {n}": "Download parts: {n}",
    "وصل رابط من المتصفح": "Got a link from the browser",
    "وصل رابط من المتصفح — دوس بدء التحميل":
        "Got a link from the browser - click Start download",
    "تعذر جلب الجودات — جاري التحميل بأفضل جودة":
        "Could not fetch the qualities - downloading at best quality",

    # --- حالات المهام في القايمة ---
    "في الانتظار": "Waiting",
    "في الانتظار (من آخر مرة)": "Waiting (restored from last session)",
    "جاري التحميل...": "Downloading...",
    "اكتمل": "Finished",
    "اكتمل: {title}": "Finished: {title}",
    "متوقف مؤقتاً": "Paused",
    "تم الإيقاف المؤقت": "Paused",
    "إعادة محاولة ({n}/{total})...": "Retrying ({n}/{total})...",
    "فشل: {err}": "Failed: {err}",
    "فشل التحميل": "Download failed",
    "تلقائي (أفضل جودة)": "Auto (best quality)",

    # --- نصوص التحميل والتقدم ---
    "الصوت": "audio",
    "الفيديو": "video",
    "جاري تحميل {kind}: {percent:.1f}% | السرعة: {speed}":
        "Downloading {kind}: {percent:.1f}% | Speed: {speed}",
    "جاري دمج الصوت والصورة...": "Merging audio and video...",
    "جاري دمج الصوت والصورة... (مرّت {elapsed} ثانية)":
        "Merging audio and video... ({elapsed} seconds so far)",
    "جاري التحميل: ": "Downloading: ",
    "تحميل متعدد ({n} اتصال): ": "Multi-part download ({n} connections): ",
    "{seconds} ث": "{seconds} s",
    "{m}:{s:02d} د": "{m}:{s:02d} m",
    "{h}:{m:02d} س": "{h}:{m:02d} h",
    "{prefix}{pct:.1f}% — {done:.1f}/{total:.1f} ميجا — {speed:.2f} ميجا/ث":
        "{prefix}{pct:.1f}% - {done:.1f}/{total:.1f} MB - {speed:.2f} MB/s",
    "{prefix}{done:.1f} ميجا — {speed:.2f} ميجا/ث":
        "{prefix}{done:.1f} MB - {speed:.2f} MB/s",
    " — باقي {eta}": " - {eta} left",
    "استكمال من {done:.1f} ميجا": "Resuming from {done:.1f} MB",
    "الملف موجود بالكامل": "The file is already complete",
    "الملف ناقص: {got} من {total} بايت": "Incomplete file: {got} of {total} bytes",
    "لقيت لينك الملف جوه الصفحة — بحاول تاني":
        "Found the file link inside the page - trying again",
    "السيرفر لا يدعم التحميل المتعدد — تحويل للتحميل العادي":
        "The server does not support multi-part download - switching to a normal download",
    "اتصالات التحميل ما قفلتش في الوقت المناسب":
        "The download connections did not close in time",
    "الموقع رفض اتصالات زيادة — سايبينه على {n} اتصال":
        "The site refused extra connections - keeping it at {n} connections",
    "الموقع مش بيدي أكتر من {mb:.2f} ميجا/ث — زيادة الاتصالات مش هتفيد "
    "(ثبّتنا على {conns} اتصال)":
        "The site does not give more than {mb:.2f} MB/s - more connections will not "
        "help (settled at {conns} connections)",

    # --- الحجم التقريبي في قايمة الجودات ---
    "الحجم غير معروف": "Unknown size",
    "≈ {n:.0f} ميجا": "≈ {n:.0f} MB",
    "≈ {n:.0f} كيلو": "≈ {n:.0f} KB",
    "≈ {n} بايت": "≈ {n} bytes",
    "فيديو - {h}p": "Video - {h}p",
    "صوت فقط (أفضل جودة)": "Audio only (best quality)",

    # --- نافذة اختيار الجودة ---
    "اختر جودة التحميل": "Choose the download quality",
    "اختر جودة التحميل:": "Choose the download quality:",
    "الفيديو: {title}": "Video: {title}",
    "الجودة (مع الحجم التقريبي):": "Quality (with the approximate size):",
    "تحميل": "Download",
    "إلغاء": "Cancel",

    # --- رسائل التحقق من الرابط ---
    "الرجاء إدخال الرابط أولاً.": "Please enter the link first.",
    "الرجاء إدخال رابط التحميل.": "Please enter the download link.",
    "الحافظة فاضية أو مفيش نص منسوخ.": "The clipboard is empty or has no copied text.",
    "هذا رابط ملف مباشر، يمكنك الضغط على (بدء التحميل) مباشرة.":
        "This is a direct file link, so you can click (Start download) right away.",

    # --- أخطاء الجلب والتحميل اللي بتوصل للمستخدم ---
    "حدث خطأ أثناء جلب الجودات:\nيوتيوب رفض الطلب. افتح كروم أو إيدج، "
    "سجّل دخول يوتيوب مرة واحدة، واقفل المتصفح، وبعدين جرّب تاني.":
        "An error happened while fetching the qualities:\nYouTube refused the request. "
        "Open Chrome or Edge, sign in to YouTube once, close the browser, then try again.",
    "حدث خطأ أثناء جلب الجودات:\nتعذر الوصول للفيديو أو الموقع غير مدعوم":
        "An error happened while fetching the qualities:\n"
        "Could not reach the video, or the site is not supported",
    "\n\nالتفاصيل: ": "\n\nDetails: ",
    "تعذر جلب بيانات الفيديو": "Could not fetch the video info",
    "ده لينك قناة أو قائمة تشغيل، مش فيديو.\nافتح الفيديو اللي عايزه وانسخ رابطه "
    "من شريط العنوان، والبرنامج هينزّل الفيديو ده لوحده.":
        "This is a channel or playlist link, not a video.\nOpen the video you want, copy "
        "its link from the address bar, and the app will download that video on its own.",
    "اللي نزل ده صفحة ويب مش الملف نفسه.\nافتح اللينك في المتصفح ودوس زرار التحميل، "
    "أو انسخ لينك الملف مباشرة.":
        "What downloaded is a web page, not the file itself.\nOpen the link in the "
        "browser and click the download button, or copy the file link directly.",
    "اللينك ده صفحة ويب مش ملف مباشر.\nافتح اللينك في المتصفح ودوس زرار التحميل، "
    "أو انسخ لينك الملف نفسه.":
        "This link is a web page, not a direct file.\nOpen the link in the browser and "
        "click the download button, or copy the file link itself.",
    "يوتيوب رفض الطلب (Sign in to confirm you're not a bot).\nافتح كروم أو إيدج، "
    "سجّل دخول يوتيوب، واقفل المتصفح، وبعدين جرّب تاني.":
        "YouTube refused the request (Sign in to confirm you're not a bot).\nOpen Chrome "
        "or Edge, sign in to YouTube, close the browser, then try again.",
    "مفيش ffmpeg مثبّت، والفيديو ده مفيهوش نسخة جاهزة (صوت+صورة مع بعض).\n"
    "ثبّت ffmpeg من: Start > Mini IDM > Get ffmpeg":
        "ffmpeg is not installed, and this video has no ready-made version "
        "(audio and video together).\nInstall ffmpeg from: Start > Mini IDM > Get ffmpeg",

    # --- ffmpeg ---
    "جاري تجهيز ffmpeg...": "Preparing ffmpeg...",
    "ffmpeg جاهز — الدمج شغال": "ffmpeg is ready - merging works",
    "ffmpeg.exe مش موجود في الملف المضمّن": "ffmpeg.exe is not in the bundled file",
    "ffmpeg.exe مش موجود في الملف اللي نزل": "ffmpeg.exe is not in the downloaded file",
    "ffmpeg موجود بالفعل والدمج شغال.": "ffmpeg is already installed and merging works.",
    "الدمج (صوت + صورة بأعلى جودة) محتاج أداة مساعدة اسمها ffmpeg.\n"
    "أنزّلها دلوقتي؟ حجمها حوالي 120 ميجا، مرة واحدة بس.":
        "Merging (audio + video at top quality) needs a helper tool called ffmpeg.\n"
        "Download it now? It is about 120 MB, one time only.",
    "جاري تنزيل ffmpeg... 0%": "Downloading ffmpeg... 0%",
    "جاري تنزيل ffmpeg... {pct}%": "Downloading ffmpeg... {pct}%",
    "جاري فك الضغط...": "Extracting...",
    "ffmpeg اتنزّل — الدمج شغال دلوقتي": "ffmpeg downloaded - merging works now",
    "ffmpeg اتنزّل تمام. جرّب التحميل تاني.": "ffmpeg downloaded. Try the download again.",
    "فشل تنزيل ffmpeg": "ffmpeg download failed",
    "تعذر تنزيل ffmpeg.\nاتأكد من الإنترنت وجرّب تاني من قائمة الملف > تنزيل ffmpeg.":
        "Could not download ffmpeg.\nCheck your internet and try again from the "
        "File menu > Download ffmpeg.",

    # --- مجلدات ومسارات ---
    "مجلد الإضافة غير موجود:\n{path}": "Extension folder not found:\n{path}",
    "مش قادر أفتح المجلد:\n{path}\n{err}": "Cannot open the folder:\n{path}\n{err}",
    "المجلد غير موجود:\n{path}": "Folder not found:\n{path}",
    "تعذر فتح المجلد:\n{err}": "Could not open the folder:\n{err}",

    # --- ردود إضافة المتصفح ---
    "مسار غير معروف": "Unknown path",
    "رابط غير صالح": "Invalid link",
    "الموقع بيعمل فحص حماية (زي Cloudflare) قبل ما يديك الملف، "
    "والبرنامج مش قادر يعدّيه لوحده.\n"
    "افتح اللينك في المتصفح، استنى الصفحة تفتح، وبعدين دوس زرار "
    "التحميل من الإضافة — كده الطلب بيخرج من المتصفح نفسه.":
        "This site runs a protection check (like Cloudflare) before it serves the file, "
        "and the app cannot pass it on its own.\nOpen the link in the browser, wait for "
        "the page to load, then click the extension's download button so the request "
        "comes from the browser itself.",
    "الموقع طالب تأكيد إنك مش روبوت قبل التحميل.\n"
    "افتح اللينك في المتصفح وعدّي التأكيد، وبعدين دوس زرار التحميل "
    "من الإضافة.":
        "The site wants a human check before the download.\nOpen the link in the browser, "
        "pass the check, then click the extension's download button.",
    "محتاج تسجيل دخول": "sign-in required",
    "الموقع رافض التحميل المباشر": "the site refuses direct downloads",
    "طلبات كتير على الموقع في وقت قصير": "too many requests in a short time",
    "الموقع واقع أو بيحمي نفسه": "the site is down or protecting itself",
    "{host} رجّع {code} — {why}.\n"
    "افتح اللينك في المتصفح ودوس زرار التحميل من الإضافة، "
    "لأن الطلب كده بيخرج من المتصفح ومعاه الكوكيز.":
        "{host} returned {code} - {why}.\nOpen the link in the browser and click the "
        "extension's download button, so the request goes out from the browser with "
        "its cookies.",
    "التحميل المتعدد فشل — بحاول باتصال واحد":
        "Multi-connection download failed - retrying with a single connection",
    "الاتصال قطع — بحاول تاني ({n}/{total})...":
        "Connection dropped - retrying ({n}/{total})...",
    "الرابط ده على الشبكة الداخلية — البرنامج مش بينزّل منه لأسباب أمان":
        "This link points to your local network - the app will not download from it "
        "for security reasons",
    "طلبات كتير — استنى شوية وجرّب تاني": "Too many requests - wait a moment and try again",
    "العنوان اللي الرابط بيوصل له داخلي — التحميل اتوقف لأسباب أمان":
        "This link resolves to a local address - the download was stopped for "
        "security reasons",
    "تحويلات كتير على الرابط — التحميل اتوقف":
        "Too many redirects on this link - the download was stopped",
    "تم مسح الربط. أول طلب جديد من إضافة المتصفح هيربط من جديد.":
        "Binding cleared. The next request from the browser extension will pair again.",
    "إعادة ضبط الربط (المتصفح)": "Reset browser binding",
    # --- تحديث yt-dlp ---
    "تحديث yt-dlp الآن": "Update yt-dlp now",
    "التحديث محتاج إذن كتابة في مجلد البرنامج — نزّل النسخة الجديدة يدويًا أو شغّل البرنامج كمسؤول":
        "The update needs write permission in the app folder - download the new "
        "version manually or run the app as administrator",
    "ملف التحديث تالف": "The update file is corrupt",
    "ملف التحديث مش فيه yt_dlp": "The update file does not contain yt_dlp",
    "تعذر تركيب التحديث": "Could not install the update",
    "تعذر تنزيل التحديث — اتأكد من الإنترنت":
        "Could not download the update - check your connection",
    "السيرفر رفض تنزيل التحديث": "The server refused to send the update",
    "مفيش لينك تحديث متاح": "No update link is available",
    "الإصدار الجديد من yt-dlp مش بيشتغل على نسخة بايثون دي":
        "The new yt-dlp version does not run on this Python version",
    "الإصدار الجديد من yt-dlp محتاج نسخة بايثون أحدث":
        "The new yt-dlp version needs a newer Python",
    "تعذر تحديث yt-dlp": "Could not update yt-dlp",
    "جاري تحديث yt-dlp...": "Updating yt-dlp...",
    "yt-dlp اتحدّث لـ {version} — هيتفعّل بعد إعادة تشغيل البرنامج":
        "yt-dlp updated to {version} - it takes effect after you restart the app",
    "تعذر تحديث yt-dlp: {why}": "Could not update yt-dlp: {why}",
    "yt-dlp محتاج يتحدّث عشان يوتيوب يفضل شغال، ومجلد البرنامج مش بيسمح بالكتابة. شغّل البرنامج كمسؤول مرة واحدة، أو استخدم الملف ← تحديث yt-dlp الآن بعد ما تظبط الإذن.":
        "yt-dlp needs to update to keep YouTube working, but the app folder is not "
        "writable. Run the app as administrator once, or use File > Update yt-dlp "
        "now after fixing the permission.",
    # --- تحديث البرنامج نفسه ---
    "فحص التحديثات": "Check for updates",
    "لا تسأل عن التحديثات": "Do not ask about updates",
    "قناة تجريبية": "Prerelease channel",
    "تعذر تحديث البرنامج": "Could not update the app",
    "تعذر تحديث البرنامج: {why}": "Could not update the app: {why}",
    "تعذر الاتصال بسيرفر التحديث — اتأكد من الإنترنت":
        "Could not reach the update server - check your connection",
    "سيرفر التحديث رفض الطلب": "The update server refused the request",
    "لينك التحديث مش https أو من مصدر مش معروف":
        "The update link is not https, or comes from an unknown source",
    "مفيش checksum للإصدار الجديد، فمش هنشغّل أي ملف مش متحقق منه":
        "The new version has no checksum, so nothing unverified will be run",
    "الـsha256 مش مطابق — الملف اتشال ومش هيتشغّل":
        "The sha256 does not match - the file was deleted and will not be run",
    "حجم التحديث أكبر من المسموح": "The update is bigger than the allowed size",
    "الملف اللي نزل فاضي": "The downloaded file is empty",
    "ملف التحديث مش موجود": "The update file is missing",
    "تعذر تشغيل المثبّت": "Could not start the installer",
    "الإصدار الجديد مفيهوش ملف تثبيت": "The new version has no installer file",
    "أنت على أحدث إصدار ({version})": "You are on the latest version ({version})",
    "في إصدار جديد {version} — بجيب الهاش...":
        "New version {version} is out - fetching its hash...",
    "جاري تنزيل التحديث {version}...": "Downloading update {version}...",
    "تعذر تنزيل التحديث: {why}": "Could not download the update: {why}",
    "التحديث {version} نزل والهاش مطابق":
        "Update {version} downloaded and its hash matches",
    "في إصدار جديد {version}.\nالتحميل من هنا:\n{link}":
        "New version {version} is out.\nDownload it here:\n{link}",
    "في إصدار جديد {version} — نزّله من {link}":
        "New version {version} is out - download it from {link}",
    "التحديث {version} نزل والهاش مطابق.\nنقفل البرنامج ونثبّته دلوقتي؟":
        "Update {version} downloaded and its hash matches.\nClose the app and "
        "install it now?",
    "جاري تثبيت التحديث {version}...": "Installing update {version}...",
    "تم تثبيت التحديث {version} بنجاح":
        "Update {version} was installed successfully",
    "الرابط موجود في الطابور بالفعل": "This link is already in the queue",
    "تم إرسال الرابط إلى البرنامج — اختر الجودة ودوس بدء التحميل":
        "Link sent to the app - pick a quality and click Start download",
}


# --- تشكيل العربي على لينكس/ماك ---
# Tk على X11 مش بيعمل تشكيل ولا ترتيب للحروف العربية، بيرسم كل حرف لوحده
# ومن الشمال لليمين، فالنص بيطلع مقطّع وبالعكس. على ويندوز Tk بيستخدم محرك
# النصوص بتاع النظام فالموضوع سليم. بنشكّل النص بنفسنا قبل الرسم على غير ويندوز.
_SHAPING_ACTIVE = False
_reshape = None
_bidi_display = None
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")


def _enable_arabic_shaping():
    """بتفعّل التشكيل لو إحنا على لينكس/ماك والمكتبتين متاحين. بترجع True/False."""
    global _SHAPING_ACTIVE, _reshape, _bidi_display
    if os.name == "nt":
        return False
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
    except Exception:
        return False
    _reshape = arabic_reshaper.reshape
    _bidi_display = get_display
    _SHAPING_ACTIVE = True
    return True


def _shape_arabic(text):
    """تشكيل + ترتيب بصري للنص العربي (لو التشكيل مفعّل وفيه عربي فعلًا)."""
    if not _SHAPING_ACTIVE or not text or not _ARABIC_RE.search(text):
        return text
    try:
        return _bidi_display(_reshape(text))
    except Exception:
        return text


def _t(text, raw=False, **kw):
    """ترجمة نص واحد للغة الحالية.

    المفتاح هو النص العربي بالحرف، فلو النص مش في الجدول بيرجع زي ما هو.
    لو اتبعتت قيم ({اسم}=قيمة) بتتحط في القالب بعد الترجمة.
    raw=True معناها النص ده مش بيروح للواجهة (بيروح للإضافة أو لملف) فما
    يتشكّلش — التشكيل بيحوّل الحروف لشكلها البصري وبيفسد النص في JSON."""
    out = _AR_EN.get(text, text) if _LANG == "en" else text
    if kw:
        out = out.format(**kw)
    return out if raw else _shape_arabic(out)


def _ltr():
    """اتجاه الواجهة: إنجليزي من الشمال لليمين، وعربي من اليمين للشمال."""
    return _LANG == "en"


def _align():
    """محاذاة النصوص: يسار للإنجليزي، يمين للعربي."""
    return "left" if _ltr() else "right"


def _anchor():
    """مرساة العناصر (Labels/الأعمدة): w للإنجليزي، e للعربي."""
    return "w" if _ltr() else "e"


# --- ملف الحالة (الحجم، التكبير، اللغة، باقي الإعدادات) ---
def _state_file():
    return os.path.join(os.path.expanduser("~"), ".miniidm_state.json")


def _load_state_file(path=None):
    """يقرأ ملف الحالة كله — قاموس فاضي لو الملف مش موجود أو بايظ."""
    try:
        with open(path or _state_file(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state_file(state, path=None):
    """يكتب ملف الحالة كامل. بيرجع True لو اتحفظ، وFalse من غير ما يوقف البرنامج.

    الكتابة بقت ذرّية (ملف مؤقت ثم os.replace): قبل كده كان بيكتب فوق الملف
    مباشرة، فأي انقطاع في النص كان بيفسد الإعدادات والطابور مع بعض."""
    target = path or _state_file()
    tmp = target + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, target)
        return True
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _state_language(state):
    """اللغة من قاموس الحالة — عربي هي الافتراضية لو القيمة مش معروفة."""
    lang = (state or {}).get("language")
    return lang if lang in _LANGS else "ar"


def _saved_language():
    """اللغة المحفوظة من آخر مرة — بتتقرأ قبل بناء الواجهة."""
    return _state_language(_load_state_file())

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
            user32.AppendMenuW(menu, self.MF_STRING, 1, _t("فتح Mini IDM"))
            user32.AppendMenuW(menu, self.MF_STRING, 2, _t("خروج نهائي"))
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


# مواقع كتير بترفض طلبات من غير User-Agent معقول فبتضرب 403. زمان كنا بنقول
# إننا كروم 131، وده طلع بيضر أكتر ما بينفع: البصمة (TLS/HTTP2) مش بصمة كروم،
# فمواقع بتحمي نفسها بفحص البصمة بترفض الطلب (w3.org رجّع 403، وHetzner قطع
# الاتصال)، بينما نفس الطلب بـ UA صادق عدّى 206. فبقى الافتراضي UA محايد
# بيقول الحقيقة، والبصمة الحقيقية بتيجي من curl_cffi لما يكون متثبت.
APP_VERSION = "3.14.5"
NEUTRAL_UA = ("MiniIDM/%s (+https://github.com/aymankhalel1-ux/mini-IDM)"
              % APP_VERSION)
# اسم قديم، لسه مستخدم في أماكن كتير — بيشاور على نفس القيمة
BROWSER_UA = NEUTRAL_UA
# البصمة اللي بنقلّدها بـ curl_cffi لما الموقع يرفض requests العادي
IMPERSONATE_TARGET = "chrome"
MAX_REDIRECTS = 5          # أقصى عدد تحويلات بنمشي فيها في الطلب الواحد


def _ytdlp_impersonate():
    """خيار impersonate لـ yt-dlp — بس لو curl_cffi متثبت.
    مواقع زي Vimeo بترفض أي طلب من غير بصمة متصفح حقيقية."""
    if _cffi_requests is None:
        return {}
    try:
        return {"impersonate": IMPERSONATE_TARGET}
    except Exception:
        return {}


# ===== حماية السيرفر المحلي =====
# حد المعدّل لكل مسار لوحده، ولكل مصدر لوحده: طلبات موقع مرفوضة ما بتاكلش من
# ميزانية طلبات الإضافة الشرعية. ومصدر بيكرر الرفض بياخد عقوبة تصاعدية.
RATE_WINDOW = 60
RATE_LIMITS = {"ping": 120, "add": 30, "open": 30, "check": 60, "show": 60}
RATE_DEFAULT_LIMIT = 40
REJECT_FREE = 5          # عدد رفوض مسموح قبل ما العقوبة تبدأ
PENALTY_BASE = 2         # ثواني
PENALTY_MAX = 60
TOKEN_HEADER = "X-MiniIDM-Token"

# ===== حفظ الطابور (3.14.3) =====
# بنحفظ المهام اللي لسه ليها لازمة (منتظرة/شغالة/متوقفة/فاشلة) في ملف الحالة،
# وبنرجّعها لما البرنامج يفتح تاني. المكتملة والمحذوفة مش بتتحفظ.
QUEUE_MAX_SAVED = 200          # أقصى عدد مهام بنحفظها
QUEUE_SAVE_INTERVAL = 2.0      # ثواني بين حفظة وحفظة أثناء التحميل
QUEUE_RESTORE_STATUSES = ("waiting", "paused", "failed")


class DownloadManagerApp:
    def __init__(self, root):
        global _LANG
        # تشكيل العربي لازم يتفعّل قبل أي نص في الواجهة (على لينكس/ماك بس)
        _enable_arabic_shaping()
        self.root = root
        # اللغة قبل أي نص في الواجهة: بنقراها من ملف الحالة عشان العنوان
        # والقوايم والأزرار يتكتبوا باللغة الصح من أول مرة
        _LANG = _saved_language()
        # رقم الإصدار بره الترجمة عشان ما يحتاجش تعديل في الجدول كل مرة
        self.root.title(_t("مدير التحميلات") + " - Mini IDM " + APP_VERSION)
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
        # تحديث البرنامج نفسه: وقت آخر فحص، وإعداد «لا تسأل»، وقفل يمنع فحصين مع بعض
        self._app_update_checked_at = 0.0
        self._skip_updates = False
        self._prerelease_channel = False
        self._app_update_busy = False

        # طابور التحميلات: قائمة مهام + عامل خلفي بينزّلها واحدة ورا التانية
        self.jobs = []
        self._job_counter = 0
        self._active_job = None
        self._queue_lock = threading.Lock()
        self._ui_refresh_pending = False
        self._state_lock = threading.Lock()
        self._queue_saved_at = 0.0
        self._queue_dirty = False
        # ملف الحالة بيتقرا مرة واحدة: منه بنرجّع الطابور قبل ما العامل يبدأ
        # (لو استنينا بعد بناء الواجهة، العامل ممكن ياخد مهمة قبل ما نرجّع الباقي)
        saved = _load_state_file(_state_file())
        self._saved_state = saved if isinstance(saved, dict) else {}
        try:
            self._restore_queue(self._saved_state)
        except Exception:
            pass
        threading.Thread(target=self._queue_worker, daemon=True).start()

        # مستمع محلي لإضافة المتصفح: بيستقبل روابط من الإضافة على نفس الجهاز بس
        self._extension_listener_on = False
        self._rate_hits = []
        self._rate_buckets = {}
        self._reject_log = {}
        self._penalty_until = {}
        self._penalty_level = {}
        self._api_token = None       # توكن الربط مع الإضافة (trust on first use)
        self._rate_lock = threading.Lock()
        self._server = None
        threading.Thread(target=self._start_extension_listener, daemon=True).start()

        # نص سطر الحالة وقيمة الشريط محفوظين، عشان إعادة بناء الواجهة (لما
        # اللغة تتغير) ترجّعهم زي ما كانوا
        self._status_text = _t("جاهز للتحميل")
        self._progress_value = 0.0
        # إعدادات الواجهة اللي بتتحفظ في عناصرها — بتتقرأ قبل بناء الواجهة
        # عشان إعادة البناء تحافظ عليها
        self.queue_visible = True
        self._sort_on = True
        self._clip_on = True
        self._clip_last = ""
        self._build_ui()
        # استرجاع حالة النافذة والقايمة من آخر مرة (الحجم، التكبير، إخفاء القايمة)
        self._apply_saved_state()
        # لو المثبّت كان اشتغل آخر مرة، الإصدار ده هو الجديد — نقول تم التثبيت مرة واحدة
        try:
            self._report_installed_update()
        except Exception:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        # مراقبة الحافظة: أول ما تنسخ رابط تحميل يتحط في الخانة لوحده
        try:
            self.root.after(2500, self._watch_clipboard)
        except Exception:
            pass
        # أيقونة جنب الساعة
        self._tray = None
        self._init_tray()

    def _build_ui(self):
        # قائمة بسيطة: تصغير للنافذة (يفضل شغال) أو خروج نهائي
        menubar = tk.Menu(self.root)
        filemenu = tk.Menu(menubar, tearoff=0)
        filemenu.add_command(label=_t("تنزيل ffmpeg (للدمج)"), command=lambda: self._install_ffmpeg_async(True))
        filemenu.add_command(label=_t("فتح مجلد إضافة المتصفح (كروم/إيدج)"), command=self.open_extension_folder)
        filemenu.add_command(label=_t("تصغير (يفضل شغال في الخلفية)"), command=self.root.iconify)
        speedmenu = tk.Menu(filemenu, tearoff=0)
        self._speed_var = tk.StringVar(value=str(self._speed_limit // 1048576) if self._speed_limit else "0")
        for _label, _val in ((_t("بلا حد"), "0"), (_t("1 ميجا/ث"), "1"),
                             (_t("2 ميجا/ث"), "2"), (_t("5 ميجا/ث"), "5"),
                             (_t("10 ميجا/ث"), "10")):
            speedmenu.add_radiobutton(label=_label, value=_val,
                                      variable=self._speed_var,
                                      command=self._on_speed_limit_changed)
        filemenu.add_cascade(label=_t("حد السرعة"), menu=speedmenu)
        self._sort_var = tk.BooleanVar(value=self._sort_on)
        filemenu.add_checkbutton(label=_t("ترتيب التحميلات في مجلدات (فيديو/مضغوط/...)"),
                                 variable=self._sort_var, command=self._on_sort_toggle)
        self._clip_var = tk.BooleanVar(value=self._clip_on)
        filemenu.add_checkbutton(label=_t("مراقبة الحافظة (تلتقط الرابط لوحدها)"),
                                 variable=self._clip_var, command=self._on_clip_toggle)
        filemenu.add_separator()
        filemenu.add_command(label=_t("إعادة ضبط الربط (المتصفح)"),
                             command=self._reset_binding)
        filemenu.add_command(label=_t("تحديث yt-dlp الآن"),
                             command=lambda: self._maybe_update_ytdlp_async(force=True))
        filemenu.add_command(label=_t("فحص التحديثات"),
                             command=lambda: self._maybe_check_app_update_async(force=True))
        self._skip_updates_var = tk.BooleanVar(value=bool(getattr(self, "_skip_updates", False)))
        filemenu.add_checkbutton(label=_t("لا تسأل عن التحديثات"),
                                 variable=self._skip_updates_var,
                                 command=self._on_skip_updates_toggle)
        self._prerelease_var = tk.BooleanVar(
            value=bool(getattr(self, "_prerelease_channel", False)))
        filemenu.add_checkbutton(label=_t("قناة تجريبية"),
                                 variable=self._prerelease_var,
                                 command=self._on_prerelease_channel_toggle)
        filemenu.add_separator()
        filemenu.add_command(label=_t("خروج نهائي"), command=self._quit_app)
        menubar.add_cascade(label=_t("الملف"), menu=filemenu)
        # زرار اللغة جنب قايمة الملف: بيعرض اسم اللغة التانية، ودوسة واحدة بتقلب الواجهة
        menubar.add_command(label=self._language_label(), command=self._switch_language)
        try:
            self.root.config(menu=menubar)
        except Exception:
            pass
        # إطار الرابط
        url_frame = ttk.LabelFrame(self.root, text=_t("رابط التحميل (فيديو أو ملف مباشر)"), padding=10)
        url_frame.pack(fill="x", padx=15, pady=10)

        self.url_entry = ttk.Entry(url_frame, width=55, justify=_align())
        self.url_entry.pack(side="left", padx=(0, 10), expand=True, fill="x")
        # Ctrl+V ممكن ما يشتغلش لما الكيبورد يكون عربي، فبنربطه يدوياً
        self.url_entry.bind("<Control-v>", self._on_paste_key)
        self.url_entry.bind("<Control-V>", self._on_paste_key)
        self.url_entry.bind("<KeyRelease>", self._on_url_changed)

        self.fetch_btn = ttk.Button(url_frame, text=_t("جلب الجودات"), command=self.start_fetch_qualities)
        self.fetch_btn.pack(side="right")

        # زر لصق: بديل مضمون لـ Ctrl+V في أي لغة كيبورد
        self.paste_btn = ttk.Button(url_frame, text=_t("لصق"), command=self.paste_url)
        self.paste_btn.pack(side="right", padx=(0, 5))

        # إطار اختيار الجودة (لليوتيوب)
        quality_frame = ttk.Frame(self.root, padding=(15, 5))
        quality_frame.pack(fill="x")

        ttk.Label(quality_frame, text=_t("الجودة (للفيديو):")).pack(side="left", padx=(0, 10))
        self.quality_combo = ttk.Combobox(quality_frame, state="readonly", width=35,
                                          justify=_align())
        self.quality_combo.set(_t("اختر الجودة بعد جلبها (أو اتركه للروابط المباشرة)"))
        self.quality_combo.pack(side="left", fill="x", expand=True)

        # عدد الأجزاء المتوازية — أكثر = أسرع مع السيرفرات اللي بتحدد سرعة الاتصال
        ttk.Label(quality_frame, text=_t("عدد الأجزاء:")).pack(side="left", padx=(15, 5))
        self.parts_combo = ttk.Combobox(quality_frame, state="readonly", width=5,
                                        values=("4", "8", "16", "32"))
        self.parts_combo.set("8")
        self.parts_combo.pack(side="left")
        self.parts_combo.bind("<<ComboboxSelected>>", self._on_parts_changed)

        # إطار مسار الحفظ
        path_frame = ttk.Frame(self.root, padding=(15, 10))
        path_frame.pack(fill="x")

        ttk.Label(path_frame, text=_t("مسار الحفظ:")).pack(side="left", padx=(0, 10))
        self.path_label = ttk.Label(path_frame, text=self.save_path, relief="sunken",
                                    width=42, anchor=_anchor())
        self.path_label.pack(side="left", padx=(0, 10), fill="x", expand=True)

        ttk.Button(path_frame, text=_t("تغيير المسار"), command=self.choose_directory).pack(side="right")
        ttk.Button(path_frame, text=_t("فتح المجلد"), command=self.open_save_folder).pack(side="right", padx=(0, 5))

        # شريط التقدم والحالة
        progress_frame = ttk.LabelFrame(self.root, text=_t("حالة التحميل"), padding=10)
        progress_frame.pack(fill="x", padx=15, pady=10)

        self.progress_bar = ttk.Progressbar(progress_frame, orient="horizontal", length=540,
                                            mode="determinate", value=self._progress_value)
        self.progress_bar.pack(pady=5)

        self.status_label = ttk.Label(progress_frame, text=self._status_text, anchor=_anchor())
        self.status_label.pack(fill="x")

        # أزرار الطابور
        queue_btn_frame = ttk.Frame(self.root, padding=(15, 5))
        queue_btn_frame.pack(fill="x")

        self.download_btn = ttk.Button(queue_btn_frame, text=_t("بدء التحميل"),
                                       command=self.start_download)
        self.download_btn.pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text=_t("إيقاف مؤقت"),
                   command=self.pause_selected).pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text=_t("متابعة"),
                   command=self.resume_selected).pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text=_t("إعادة المحاولة"),
                   command=self.retry_selected).pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text=_t("حذف"),
                   command=self.delete_selected).pack(side="left", padx=(0, 5))
        ttk.Button(queue_btn_frame, text=_t("مسح المكتمل"),
                   command=self.clear_finished).pack(side="left")

        # قائمة التحميلات
        queue_frame = ttk.LabelFrame(self.root, text=_t("قائمة التحميلات"), padding=5)
        queue_frame.pack(fill="both", expand=True, padx=15, pady=5)

        # زر تصغير/تكبير القائمة
        self.queue_toggle_btn = ttk.Button(
            queue_frame,
            text=_t("تصغير القائمة") if self.queue_visible else _t("تكبير القائمة"),
            command=self.toggle_queue)
        self.queue_toggle_btn.pack(anchor="w")

        self.queue_tree = ttk.Treeview(queue_frame, columns=("status", "progress"),
                                       show="tree headings", height=8)
        self.queue_tree.heading("#0", text=_t("الرابط / الاسم"))
        self.queue_tree.heading("status", text=_t("الحالة"))
        self.queue_tree.heading("progress", text=_t("النسبة"))
        self.queue_tree.column("#0", width=380, anchor=_anchor())
        self.queue_tree.column("status", width=130, anchor=_anchor())
        self.queue_tree.column("progress", width=70, anchor=_anchor())
        self.queue_tree.pack(fill="both", expand=True)

        # زر "عن البرنامج" + سطر المطوّر — زي بطاقة About في تطبيق العربية
        ttk.Button(self.root, text=_t("عن البرنامج"), command=self.show_about).pack(pady=(0, 2))
        ttk.Label(self.root, text=_t("المطوّر: أيمن خليل — aymankhalel@hotmail.com")).pack(pady=(0, 10))

    def _language_label(self):
        """اسم اللغة اللي الزرار بينقلك ليها — كل لغة باسمها هي."""
        return "English" if not _ltr() else _t("العربية")

    def _switch_language(self):
        """يقلب الواجهة بين عربي وإنجليزي.

        بنحفظ اللغة في ملف الحالة الأول، وبعدين نعيد بناء الواجهة في نفس
        العملية — مش إعادة تشغيل البرنامج — عشان التحميلات الشغالة والطابور
        والإعدادات كلها تفضل زي ما هي، والنصوص بس اللي بتتبدّل."""
        global _LANG
        _LANG = "en" if _LANG == "ar" else "ar"
        self._save_window_state()
        # إعادة البناء بتتأجل لآخر الدورة: القايمة اللي فيها الزرار ده نفسه
        # بتتهدم جوه الإعادة، وده مش آمن من جوه أمر القايمة على طول
        try:
            self.root.after_idle(self._rebuild_ui)
        except Exception:
            self._rebuild_ui()

    def _rebuild_ui(self):
        """يهدم عناصر الواجهة ويبنيها تاني باللغة الجديدة."""
        url_text = ""
        try:
            url_text = self.url_entry.get()
        except Exception:
            url_text = ""
        # القايمة القديمة بتتشال الأول عشان ما تفضلش معلّقة في النافذة
        try:
            old_menu = self.root["menu"]
            self.root.config(menu="")
            old_menu.destroy()
        except Exception:
            pass
        for child in list(self.root.winfo_children()):
            try:
                child.destroy()
            except Exception:
                pass
        # الجودات اللي اتجابت باللغة القديمة مش هتنفع في الجديدة — بتتجاب تاني
        self.available_qualities.clear()
        self._qualities_url = None
        self._quality_dialog_open = False
        self._build_ui()
        self._restore_after_rebuild(url_text)

    def _restore_after_rebuild(self, url_text):
        """يرجّع اللي كان على الشاشة قبل إعادة البناء: الرابط والقايمة والاختيار."""
        try:
            if url_text:
                self.url_entry.delete(0, tk.END)
                self.url_entry.insert(0, url_text)
        except Exception:
            pass
        try:
            self.parts_combo.set(str(self._parts_value))
        except Exception:
            pass
        if not self.queue_visible:
            self.queue_tree.pack_forget()
        # سطر الحالة: لو فيه تحميل شغال بيتحدث لوحده كل لحظة، ولو مفيش بنرجّعه
        # للحالة الافتراضية باللغة الجديدة بدل ما يفضل بنص اللغة القديمة
        if self._active_job is None:
            self.update_status(_t("جاهز للتحميل"), self._progress_value)
        self._do_refresh_queue_ui()
        if self._active_job is not None:
            try:
                self.queue_tree.selection_set(str(self._active_job["id"]))
            except Exception:
                pass

    def show_about(self):
        """نافذة تعريف بالبرنامج والمطوّر."""
        if self._extension_listener_on:
            ext = _t("إضافة المتصفح: شغالة (افتح أي فيديو ودوس زرار التحميل)")
        else:
            ext = _t("إضافة المتصفح: مش شغالة (المنفذ مشغول)")
        messagebox.showinfo(
            _t("عن البرنامج"),
            _t("Mini IDM — مدير التحميلات\n"
               "الإصدار 1.0\n\n"
               "المطوّر: أيمن خليل\n"
               "البريد الإلكتروني:\n"
               "aymankhalel@hotmail.com\n"
               "aymankhalel1@gmail.com\n\n")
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
            messagebox.showwarning(_t("تنبيه"), _t("الحافظة فاضية أو مفيش نص منسوخ."))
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
        self.update_status(_t("ترتيب المجلدات: {state}",
                              state=_t("شغال" if self._sort_on else "مقفول")), 0)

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
        self.update_status(_t("مراقبة الحافظة: {state}",
                              state=_t("شغالة" if self._clip_on else "مقفولة")), 0)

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
            self.update_status(_t("رابط جديد في الحافظة — دوس «جلب الجودات»"), 0)
        except Exception:
            pass

    def open_extension_folder(self):
        """يفتح مجلد إضافة المتصفح المرفقة مع البرنامج."""
        ext_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "extension")
        if not os.path.isdir(ext_dir):
            messagebox.showwarning(_t("تنبيه"),
                                   _t("مجلد الإضافة غير موجود:\n{path}", path=ext_dir))
            return
        try:
            if os.name == "nt":
                os.startfile(ext_dir)
            else:
                subprocess.Popen(["xdg-open", ext_dir])
        except Exception as e:
            messagebox.showwarning(_t("تنبيه"),
                                   _t("مش قادر أفتح المجلد:\n{path}\n{err}",
                                      path=ext_dir, err=e))

    def open_save_folder(self):
        """يفتح مجلد التحميل في مستكشف الملفات — زي IDM."""
        folder = self.save_path
        if not os.path.isdir(folder):
            messagebox.showwarning(_t("تنبيه"),
                                   _t("المجلد غير موجود:\n{path}", path=folder))
            return
        try:
            if os.name == "nt":
                os.startfile(folder)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as e:
            messagebox.showerror(_t("خطأ"),
                                 _t("تعذر فتح المجلد:\n{err}", err=e))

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
            ydl_opts.update(_ytdlp_impersonate())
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
        # فحص تاني للعنوان لحظة التنفيذ (الاسم ممكن يتغيّر بعد وقت الإضافة)
        if self._url_is_internal(url):
            raise RuntimeError(_t(
                "الرابط ده على الشبكة الداخلية — البرنامج مش بينزّل منه "
                "لأسباب أمان", raw=True))
        if self.is_youtube_url(url) and "watch?v=" not in url:
            raise RuntimeError(_t(
                "ده لينك قناة أو قائمة تشغيل، مش فيديو.\n"
                "افتح الفيديو اللي عايزه وانسخ رابطه من شريط العنوان، "
                "والبرنامج هينزّل الفيديو ده لوحده."))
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

    @classmethod
    def _instance_id(cls):
        """معرّف مبهم للنسخة بدل اسم المستخدم اللي كان بيطلع في /ping.
        الغرض الوحيد: نعرف اللي بيرد نسخة نفس المستخدم ولا مستخدم تاني على نفس
        الجهاز (كل مستخدم ليه نسخته). إحنا هاش مش الاسم، و/ping نفسه بقى مش
        متاح لصفحات الويب أصلاً."""
        try:
            return hashlib.sha256((cls._instance_user or "").encode("utf-8")).hexdigest()[:12]
        except Exception:
            return ""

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

    def _rate_state(self):
        """عدّادات الحد والعقوبة. بتتبني عند أول استخدام عشان الاختبارات
        والأجسام البديلة تشتغل من غير تهيئة زيادة."""
        if getattr(self, "_rate_buckets", None) is None:
            self._rate_buckets = {}
        if getattr(self, "_reject_log", None) is None:
            self._reject_log = {}
        if getattr(self, "_penalty_until", None) is None:
            self._penalty_until = {}
        if getattr(self, "_penalty_level", None) is None:
            self._penalty_level = {}
        if getattr(self, "_rate_lock", None) is None:
            self._rate_lock = threading.Lock()
        return self._rate_buckets, self._reject_log, self._penalty_until, self._penalty_level

    def _source_key(self, handler):
        """مين اللي بيبعت: الأصل (Origin) لو موجود، وإلا اتصال محلي.
        كل مصدر ليه عدّاده، فموقع مش بيتقدر ياكل ميزانية غيره."""
        try:
            origin = (handler.headers.get("Origin") or "").strip().lower()
        except Exception:
            origin = ""
        if origin:
            return "origin:" + origin[:120]
        try:
            addr = handler.client_address[0] if getattr(handler, "client_address", None) else ""
        except Exception:
            addr = ""
        return "local:" + (addr or "127.0.0.1")

    def _penalize_locked(self, source, now):
        """عقوبة تصاعدية لمصدر بيكرر الرفض (لازم الـ lock ماسك)."""
        level = self._penalty_level.get(source, 0) + 1
        delay = min(PENALTY_BASE * (2 ** (level - 1)), PENALTY_MAX)
        self._penalty_level[source] = level
        self._penalty_until[source] = now + delay
        return delay

    def _note_reject(self, source):
        """طلب اترفض (أصل غلط أو توكن غلط): مش بياخد من ميزانية المسار،
        بس بيتحسب على المصدر، ولو كترت رفوضه بيتحبس شوية."""
        if not source:
            return
        now = time.time()
        buckets, rejects, until, _levels = self._rate_state()
        with self._rate_lock:
            hits = [t for t in rejects.get(source, []) if now - t < RATE_WINDOW]
            hits.append(now)
            rejects[source] = hits
            if len(hits) >= REJECT_FREE:
                self._penalize_locked(source, now)

    def _rate_ok(self, bucket="other", source="local"):
        """حد المعدّل لكل مسار ولكل مصدر. بيرجع False لو تجاوز، أو لو المصدر
        محبوس بعقوبة. الطلبات المرفوضة ما بتوصلش هنا أصلاً (شوف _note_reject)."""
        now = time.time()
        source = source or "local"
        buckets, rejects, until, _levels = self._rate_state()
        with self._rate_lock:
            if until.get(source, 0.0) > now:
                return False
            key = (bucket, source)
            hits = [t for t in buckets.get(key, []) if now - t < RATE_WINDOW]
            limit = RATE_LIMITS.get(bucket, RATE_DEFAULT_LIMIT)
            if len(hits) >= limit:
                # تجاوز حد المسار: بنرفض المسار ده بس. العقوبة التصاعدية
                # مخصصة لمصدر بيكرر الرفض (أصل/توكن غلط)، مش لمسار وصل حده.
                buckets[key] = hits
                return False
            hits.append(now)
            buckets[key] = hits
            # تنظيف بسيط عشان القواميس ما تكبرش لو حد لف بمنافذ/أصول كتير
            if len(buckets) > 200:
                for k in [k for k, v in buckets.items()
                          if not v or now - v[-1] > RATE_WINDOW]:
                    buckets.pop(k, None)
            if len(rejects) > 200:
                for k in [k for k, v in rejects.items()
                          if not v or now - v[-1] > RATE_WINDOW]:
                    rejects.pop(k, None)
            return True

    def _api_origin_ok(self, handler):
        """الطلب لازم ييجي من إضافة متصفح (أو من أداة محلية من غير Origin).
        أي صفحة ويب عادية بتبعت Origin بموقعها فبتترفض.
        + فحص Host: موقع بيعمل DNS rebinding بيوصل لـ 127.0.0.1 باسم دومين،
          فبنرفض أي Host مش 127.0.0.1 أو localhost على المنفذ بتاعنا."""
        try:
            host = (handler.headers.get("Host") or "").strip().lower()
            if host:
                allowed_hosts = ("127.0.0.1:%d" % self.EXTENSION_PORT,
                                 "localhost:%d" % self.EXTENSION_PORT)
                if host not in allowed_hosts:
                    return False
            origin = (handler.headers.get("Origin") or "").strip()
            if origin and not (origin.startswith("chrome-extension://")
                               or origin.startswith("moz-extension://")):
                return False
            # طلبات الصفحات اللي مش بتبعت Origin (زي <img>) بتيجي بـ Sec-Fetch-Site
            # ماليها same-site/cross-site، فبنرفضها. طلبات الإضافة بتيجي none أو غايبة.
            site = (handler.headers.get("Sec-Fetch-Site") or "").strip().lower()
            return site in ("", "none")
        except Exception:
            return False

    def _token_ok(self, handler):
        """توكن محلي بأول استخدام (trust on first use):
        - لسه ما فيش توكن محفوظ؟ أول توكن يوصل بيتحفظ وبعد كده هو الوحيد المقبول.
        - في توكن محفوظ؟ أي توكن تاني (أو طلب من غيره) بيترفض.
        - /ping مش بيستخدم الدالة دي، فالإضافة تقدر تسأل "البرنامج شغال؟" دايماً."""
        try:
            sent = (handler.headers.get(TOKEN_HEADER) or "").strip()
        except Exception:
            sent = ""
        stored = getattr(self, "_api_token", None)
        if not stored:
            if sent:
                self._set_api_token(sent)
            return True
        return bool(sent) and hmac.compare_digest(sent, stored)

    def _set_api_token(self, token):
        """يحفظ توكن الربط (أول توكن نشوفه) في ملف الحالة."""
        token = (token or "").strip()
        if not token:
            return
        self._api_token = token
        try:
            self._save_window_state()
        except Exception:
            pass

    def _reset_binding(self):
        """إعادة ضبط الربط: بيمسح التوكن المحفوظ، فأول طلب جديد من الإضافة
        بيربط من جديد. بيستخدم لو الإضافة اتشالت واتثبتت تاني."""
        self._api_token = None
        try:
            self._save_window_state()
        except Exception:
            pass
        try:
            messagebox.showinfo(
                "Mini IDM",
                _t("تم مسح الربط. أول طلب جديد من إضافة المتصفح هيربط من جديد."))
        except Exception:
            pass

    def _api_auth_ok(self, handler, bucket="other", source=None):
        """الفحص الكامل للمسارات المحمية: الأصل + التوكن + حد المعدّل.
        رفض الأصل أو التوكن ما بياكلش من ميزانية المسار (S1/S2)."""
        try:
            src = source or self._source_key(handler)
            if not self._api_origin_ok(handler):
                self._deny = "origin"
                self._note_reject(src)
                return False
            if not self._token_ok(handler):
                self._deny = "token"
                self._note_reject(src)
                return False
            if not self._rate_ok(bucket, src):
                self._deny = "rate"
                return False
            self._deny = ""
            return True
        except Exception:
            self._deny = "token"
            return False

    def _api_open_ok(self, handler, bucket="ping"):
        """/ping: نفس فحص الأصل والـ Host، من غير توكن (الإضافة بتسأل
        "البرنامج شغال؟" قبل ما تعمل أي حاجة). وبياخد حد معدّل زي أي مسار."""
        try:
            src = self._source_key(handler)
            if not self._api_origin_ok(handler):
                self._deny = "origin"
                self._note_reject(src)
                return False
            if not self._rate_ok(bucket, src):
                self._deny = "rate"
                return False
            self._deny = ""
            return True
        except Exception:
            self._deny = "origin"
            return False

    def _ip_is_internal(self, ip):
        """هل العنوان IP داخلي/محجوز؟"""
        try:
            addr = ipaddress.ip_address(str(ip).strip("[]"))
        except Exception:
            return False        # مش عارفينه — مش هنرفض على العمي
        return bool(addr.is_private or addr.is_loopback or addr.is_link_local
                    or addr.is_reserved or addr.is_multicast or addr.is_unspecified)

    @staticmethod
    def _url_is_internal(url):
        """هل الرابط بيروح لعنوان داخلي (localhost / 192.168 / 10 / 172.16 / link-local)؟
        الطلبات الجاية من المتصفح بترفض العناوين دي، عشان مايتحولش البرنامج
        لنفق يدخل بيه أي موقع على شبكة المستخدم الداخلية."""
        try:
            host = urllib.parse.urlparse(url).hostname or ""
        except Exception:
            return True
        if not host:
            return True
        if host.lower() in ("localhost", "localhost.localdomain", "ip6-localhost"):
            return True
        try:
            infos = socket.getaddrinfo(host, None)
        except Exception:
            return False        # مش قادرين نحلّه — نسيب المحرّك يقول رأيه
        for info in infos:
            try:
                ip = ipaddress.ip_address(info[4][0])
            except Exception:
                continue
            if (ip.is_private or ip.is_loopback or ip.is_link_local
                    or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
                return True
        return False

    def _peer_ip(self, resp):
        """IP الجهاز اللي اتصلنا بيه فعلًا. ده اللي بيقفل ثغرة DNS rebinding:
        الفحص قبل الطلب بيحل الاسم، والاسم ممكن ينقلب بعد الفحص (TOCTOU)،
        فبنشوف العنوان الحقيقي للاتصال المفتوح."""
        # requests / urllib3
        try:
            conn = getattr(getattr(resp, "raw", None), "_connection", None)
            sock = getattr(conn, "sock", None)
            if sock is not None:
                return sock.getpeername()[0]
        except Exception:
            pass
        try:
            return resp.raw._fp.fp.raw._sock.getpeername()[0]
        except Exception:
            pass
        # curl_cffi
        try:
            from curl_cffi import CurlInfo
            ip = resp.curl.getinfo(CurlInfo.PRIMARY_IP)
            if isinstance(ip, bytes):
                ip = ip.decode("ascii", "ignore")
            return ip or None
        except Exception:
            pass
        return None

    def _make_session(self, job=None, force_cffi=False):
        """جلسة HTTP للمهمة: curl_cffi لو الموقع رفض البصمة العادية، وإلا requests."""
        use_cffi = force_cffi or bool(job and job.get("_use_cffi"))
        if use_cffi and _cffi_requests is not None:
            try:
                return _cffi_requests.Session(impersonate=IMPERSONATE_TARGET)
            except Exception:
                pass
        return requests.Session()

    def _safe_request(self, method, url, headers=None, stream=False, timeout=20,
                      session=None, allow_impersonate=False, job=None):
        """طلب واحد آمن: بيرفض العناوين الداخلية، بيمشي ورا التحويلات بنفسه
        (بحد أقصى MAX_REDIRECTS) وبيفحص كل عنوان جديد، وبعد كل اتصال بيتأكد
        إن IP اللي اتصلنا بيه مش داخلي (DNS rebinding بعد الفحص).

        allow_impersonate: لو الطلب اترفض ببصمة requests، جرّب تاني بـ curl_cffi
        (بصمة كروم حقيقية) وعلّم المهمة إنها تكمل على نفس المحرك."""
        hdrs = dict(headers or {})
        hdrs.setdefault("User-Agent", NEUTRAL_UA)
        sess = session or self._make_session(job)
        current = url
        tried_impersonate = False
        for hop in range(MAX_REDIRECTS + 1):
            low = current.lower()
            if not low.startswith(("http://", "https://")):
                raise RuntimeError(_t("رابط غير صالح", raw=True))
            if self._url_is_internal(current):
                raise RuntimeError(_t(
                    "الرابط ده على الشبكة الداخلية — البرنامج مش بينزّل منه "
                    "لأسباب أمان", raw=True))
            # بنطلب دايمًا stream=True عشان الاتصال يفضل مفتوح ونقدر نعرف IP
            # الجهاز اللي اتصلنا بيه فعلًا؛ لو المستدعي مش عايز ستريم بنقرا
            # الجسم بعد الفحص.
            resp = sess.request(method, current, headers=hdrs, stream=True,
                                timeout=timeout, allow_redirects=False)
            ip = self._peer_ip(resp)
            if ip and self._ip_is_internal(ip):
                try:
                    resp.close()
                except Exception:
                    pass
                raise RuntimeError(_t(
                    "العنوان اللي الرابط بيوصل له داخلي — التحميل اتوقف "
                    "لأسباب أمان", raw=True))
            if allow_impersonate and not tried_impersonate and \
                    resp.status_code in (403, 429, 503) and \
                    _cffi_requests is not None and not (job and job.get("_use_cffi")):
                # الموقع بيرفض بصمة requests — بنجرّب بصمة كروم حقيقية
                tried_impersonate = True
                try:
                    resp.close()
                except Exception:
                    pass
                alt = self._make_session(force_cffi=True)
                try:
                    resp2 = self._safe_request(method, current, headers=hdrs,
                                               stream=True, timeout=timeout,
                                               session=alt, job=job)
                except Exception:
                    raise
                if resp2.status_code < 400:
                    if job is not None:
                        job["_use_cffi"] = True
                    return resp2
                try:
                    resp2.close()
                except Exception:
                    pass
                # مش نافع برضه — نكمّل بالرد الأصلي زي ما هو
                resp = sess.request(method, current, headers=hdrs, stream=stream,
                                    timeout=timeout, allow_redirects=False)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = (resp.headers.get("location")
                       or resp.headers.get("Location") or "").strip()
                if not loc:
                    return resp
                nxt = urllib.parse.urljoin(current, loc)
                try:
                    resp.close()
                except Exception:
                    pass
                current = nxt
                continue
            if not stream:
                try:
                    resp.content          # نقرا الجسم ونفك الاتصال
                except Exception:
                    pass
            return resp
        raise RuntimeError(_t("تحويلات كتير على الرابط — التحميل اتوقف", raw=True))

    def _start_extension_listener(self):
        """سيرفر محلي صغير: الإضافة بتبعت رابط فيديو/ملف فيتضاف للطابور.
        مربوط على 127.0.0.1 بس، فمحدش من برّه الجهاز يقدر يوصله.
        لو المنفذ مشغول (مثلاً نسخة تانية من البرنامج) بيتخطى بهدوء."""
        app = self

        class _ExtensionHandler(http.server.BaseHTTPRequestHandler):
            # HTTP/1.1 عشان keep-alive (الإضافة بتعمل كذا طلب ورا بعض)
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _send_json(self, data, code=200, cors=True):
                body = json.dumps(data, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    # الرد المرفوض من غير CORS: صفحة الويب ما تقراش حتى نص الخطأ
                    if cors:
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
                # Access-Control-Allow-Private-Network ضروري في كروم الجديد:
                # من غيره كروم بيرفض أي preflight لـ 127.0.0.1 (Local Network Access)
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "X-MiniIDM-Token, Content-Type")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Access-Control-Max-Age", "600")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _deny_json(self, extra=None):
                """رد الرفض: 403 لأصل غلط، 401 لتوكن غلط، 429 لحد معدّل.
                وبنشيل CORS من الرد المرفوض عشان صفحة الويب ما تقراش حتى نصه."""
                code = {"origin": 403, "token": 401, "rate": 429}.get(
                    getattr(app, "_deny", "token"), 401)
                data = {"ok": False}
                if code == 401:
                    data["need_token"] = True
                if code == 429:
                    data["message"] = _t("طلبات كتير — استنى شوية وجرّب تاني", raw=True)
                if extra:
                    data.update(extra)
                self._send_json(data, code, cors=False)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/ping":
                    # /ping من غير توكن (الإضافة بتسأل "البرنامج شغال؟")، لكن
                    # بنفس فحص الـ Host والأصل بتاع باقي المسارات، ومفيش أي
                    # بيانات عن المستخدم في الرد (S1).
                    if not app._api_open_ok(self, "ping"):
                        self._deny_json()
                        return
                    self._send_json({"ok": True, "app": "Mini IDM",
                                     "instance": app._instance_id()})
                    return
                if parsed.path == "/check":
                    if not app._api_auth_ok(self, "check"):
                        self._deny_json()
                        return
                    self._send_json({"ok": True, "app": "Mini IDM"})
                    return
                if parsed.path in ("/add", "/open") and not app._api_auth_ok(
                        self, "add" if parsed.path == "/add" else "open"):
                    self._deny_json({"message": "unauthorized"})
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
                    # نسخة تانية من البرنامج بتحاول تفتح: نجيب النافذة لقدام ونفضل شغالين.
                    # بقت بفحص الأصل زي /ping: أي موقع يقدر يرفع النافذة فوق المستخدم ده إزعاج.
                    # ومن غير توكن، عشان نسخة تانية من نفس البرنامج تقدر تناديها.
                    if not app._api_open_ok(self, "show"):
                        self._deny_json()
                        return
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
                self._send_json({"ok": False, "message": _t("مسار غير معروف", raw=True)}, 404)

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
            return False, _t("رابط غير صالح", raw=True)
        if self._url_is_internal(url):
            return False, _t("الرابط ده على الشبكة الداخلية — البرنامج مش بينزّل منه "
                             "لأسباب أمان", raw=True)
        with self._queue_lock:
            for job in self.jobs:
                if (not job["removed"] and job["url"] == url
                        and job["status"] in ("waiting", "downloading", "paused", "retrying")):
                    return False, _t("الرابط موجود في الطابور بالفعل", raw=True)
        hdrs = self._remember_headers(url, referer, ua)
        if self._looks_like_direct_file(url):
            self._new_job(url, headers=hdrs)
            self.update_status(_t("وصل رابط من المتصفح"))
            return True, _t("تمت الإضافة إلى الطابور", raw=True)
        # فيديو: الرابط بس يروح للبرنامج، ونافذته تتجاب لقدام
        return self._extension_open_url(url)

    def _extension_open_url(self, url, referer=None, ua=None):
        """رابط فيديو جاي من الإضافة: يتحط في خانة الرابط بس (من غير تحميل)،
        ونافذة البرنامج تتجاب لقدام عشان المستخدم يختار الجودة ويدوس بدء التحميل.
        لو الرابط موجود في الطابور أصلاً بيرفضه عشان ما يتضافش مرتين."""
        if not url or not (url.startswith("http://") or url.startswith("https://")):
            return False, _t("رابط غير صالح", raw=True)
        if self._url_is_internal(url):
            return False, _t("الرابط ده على الشبكة الداخلية — البرنامج مش بينزّل منه "
                             "لأسباب أمان", raw=True)
        with self._queue_lock:
            for job in self.jobs:
                if (not job["removed"] and job["url"] == url
                        and job["status"] in ("waiting", "downloading", "paused", "retrying")):
                    return False, _t("الرابط موجود في الطابور بالفعل", raw=True)
        self._remember_headers(url, referer, ua)
        self.root.after(0, lambda: self._open_url_in_app(url))
        return True, _t("تم إرسال الرابط إلى البرنامج — اختر الجودة ودوس بدء التحميل", raw=True)

    def _open_url_in_app(self, url):
        """(في خيط الواجهة) يحط الرابط في الخانة، يجيب النافذة لقدام،
        ويجلب الجودات أوتوماتيك لو الرابط فيديو (الملف المباشر ملهوش جودة)."""
        self.url_entry.delete(0, tk.END)
        self.url_entry.insert(0, url)
        self._bring_to_front()
        if self._looks_like_direct_file(url):
            self.update_status(_t("وصل رابط من المتصفح — دوس بدء التحميل"), 0)
            return
        self.update_status(_t("جاري جلب الجودات المتاحة..."), 0)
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
        # بنحفظ آخر نص وتقدم عشان إعادة بناء الواجهة ترجّعهم زي ما كانوا
        self._status_text = text
        if progress is not None:
            self._progress_value = progress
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
            quality_label = _t("تلقائي (أفضل جودة)")
            format_code = ("bestvideo[vcodec^=avc1]+bestaudio[ext=m4a]/"
                           "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best")
        job = {
            "id": job_id, "url": url, "quality": quality_label,
            "format_code": format_code, "status": "waiting", "progress": 0.0,
            "attempts": 0, "title": url[:60],
            "error": "", "removed": False, "pause_event": threading.Event(),
            "headers": headers or self._url_headers.get(url) or {},
        }
        self._set_job_status(job, "في الانتظار")
        with self._queue_lock:
            self.jobs.append(job)
        self._refresh_queue_ui()
        return job

    # ===== حفظ الطابور واسترجاعه =====
    def _serialize_job(self, job):
        """مهمة → قاموس صغير يتحفظ في ملف الحالة.
        بنسيب المكتملة والمحذوفة برّه (مش محتاجينها بعد إعادة التشغيل)."""
        try:
            if job.get("removed") or job.get("status") == "done":
                return None
            url = str(job.get("url") or "").strip()
            if not (url.startswith("http://") or url.startswith("https://")):
                return None
            status = str(job.get("status") or "waiting")
            if status in ("downloading", "retrying"):
                status = "waiting"      # هيكمّل من ملف .part
            if status not in QUEUE_RESTORE_STATUSES:
                status = "waiting"
            headers = {}
            for k, v in (job.get("headers") or {}).items():
                try:
                    headers[str(k)] = str(v)
                except Exception:
                    continue
            return {
                "id": int(job.get("id") or 0),
                "url": url,
                "quality": str(job.get("quality") or ""),
                "format_code": str(job.get("format_code") or ""),
                "status": status,
                "progress": float(job.get("progress") or 0.0),
                "attempts": int(job.get("attempts") or 0),
                "title": str(job.get("title") or "")[:200],
                "error": str(job.get("error") or "")[:400],
                "headers": headers,
            }
        except Exception:
            return None

    def _queue_snapshot(self):
        """لقطة من المهام اللي تستاهل تتحفظ (الأحدث بحد أقصى QUEUE_MAX_SAVED)."""
        try:
            with self._queue_lock:
                jobs = list(self.jobs)
        except Exception:
            return []
        out = []
        for job in jobs:
            item = self._serialize_job(job)
            if item is not None:
                out.append(item)
        return out[-QUEUE_MAX_SAVED:]

    def _queue_changed(self, force=False):
        """بنحفظ الطابور بعد أي تغيير مهم — بس مش مع كل تحديث تقدم."""
        now = time.time()
        last = getattr(self, "_queue_saved_at", 0.0)
        if not force and (now - last) < QUEUE_SAVE_INTERVAL:
            self._queue_dirty = True
            return
        self._queue_saved_at = now
        self._queue_dirty = False
        try:
            self._save_window_state()
        except Exception:
            pass

    def _restore_queue(self, saved):
        """يرجّع مهام الطابور من ملف الحالة. أي مهمة ناقصة أو تالفة بتتخطى
        لوحدها من غير ما توقف باقي الطابور. بيرجع عدد اللي اترجع."""
        raw = (saved or {}).get("queue")
        if not isinstance(raw, list):
            return 0
        restored = 0
        max_id = 0
        jobs = []
        for item in raw[:QUEUE_MAX_SAVED]:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not (url.startswith("http://") or url.startswith("https://")):
                continue
            status = str(item.get("status") or "waiting")
            if status not in QUEUE_RESTORE_STATUSES:
                status = "waiting"
            try:
                jid = int(item.get("id") or 0)
            except (TypeError, ValueError):
                jid = 0
            try:
                progress = float(item.get("progress") or 0.0)
            except (TypeError, ValueError):
                progress = 0.0
            try:
                attempts = int(item.get("attempts") or 0)
            except (TypeError, ValueError):
                attempts = 0
            headers = item.get("headers")
            if not isinstance(headers, dict):
                headers = {}
            headers = {str(k): str(v) for k, v in headers.items()}
            job = {
                "id": jid,
                "url": url,
                "quality": str(item.get("quality") or _t("تلقائي (أفضل جودة)")),
                "format_code": str(item.get("format_code") or ""),
                "status": status,
                "progress": max(0.0, min(100.0, progress)),
                "attempts": max(0, attempts),
                "title": str(item.get("title") or url[:60]),
                "error": str(item.get("error") or ""),
                "removed": False,
                "pause_event": threading.Event(),
                "headers": headers,
                "_restored": True,
            }
            if status == "waiting":
                self._set_job_status(job, "في الانتظار (من آخر مرة)")
            elif status == "paused":
                self._set_job_status(job, "متوقف مؤقتاً")
            else:
                self._set_job_status(job, "فشل: {err}", err=job["error"][:60])
            if not job["format_code"]:
                job["format_code"] = ("bestvideo[vcodec^=avc1]+bestaudio[ext=m4a]/"
                                      "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best")
            jobs.append(job)
            max_id = max(max_id, jid)
            restored += 1
        if not jobs:
            return 0
        with self._queue_lock:
            self.jobs.extend(jobs)
            counter = getattr(self, "_job_counter", 0)
            # ترقيم جديد يبدأ بعد أكبر رقم في الملف، عشان مايتعارضش مع مهمة قديمة
            self._job_counter = max(counter, max_id)
        # أي مهمة من غير رقم (أو بأرقام مكررة) تاخد رقم جديد
        with self._queue_lock:
            seen = set()
            for job in self.jobs:
                if not job.get("id") or job["id"] in seen:
                    self._job_counter += 1
                    job["id"] = self._job_counter
                seen.add(job["id"])
        return restored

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
        self._set_job_status(job, "جاري التحميل...")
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
            self._set_job_status(job, "اكتمل")
            self.update_status(_t("اكتمل: {title}", title=job["title"]), 100)
        except _Paused:
            if job["removed"]:
                return
            job["status"] = "paused"
            self._set_job_status(job, "متوقف مؤقتاً")
            self.update_status(_t("تم الإيقاف المؤقت"), job["progress"])
        except Exception as e:
            if job["removed"]:
                return
            job["error"] = str(e)
            if job["attempts"] < self.MAX_ATTEMPTS:
                job["status"] = "retrying"
                self._set_job_status(job, "إعادة محاولة ({n}/{total})...",
                                     n=job["attempts"], total=self.MAX_ATTEMPTS)
                self._refresh_queue_ui()
                time.sleep(self.RETRY_DELAY)
                if not job["removed"]:
                    job["status"] = "waiting"
            else:
                job["status"] = "failed"
                self._set_job_status(job, "فشل: {err}", err=str(e)[:60])
                self.update_status(_t("فشل التحميل"), job["progress"])
        finally:
            if self._active_job is job:
                self._active_job = None
            self._refresh_queue_ui()

    def _set_job_status(self, job, template, **kw):
        """نص حالة ثابت للمهمة: بنحفظ القالب وقيمه مع النص، عشان القايمة
        تقدر ترسمه تاني باللغة الجديدة لو المستخدم غيّر اللغة."""
        job["status_tpl"] = template
        job["status_args"] = kw
        job["status_text"] = _t(template, **kw)

    def _job_status_text(self, job):
        """نص حالة المهمة باللغة الحالية — من القالب لو محفوظ، وإلا النص الجاهز."""
        tpl = job.get("status_tpl")
        if tpl:
            return _t(tpl, **(job.get("status_args") or {}))
        return job.get("status_text") or ""

    def _set_job_progress(self, job, text, progress=None):
        # نص جاهز بأرقام متغيّرة — بنلغي القالب الثابت عشان القايمة تعرض النص ده
        job.pop("status_tpl", None)
        job.pop("status_args", None)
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
                                       values=(self._job_status_text(job),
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
            self.queue_toggle_btn.config(text=_t("تكبير القائمة"))
            self.queue_visible = False
            if self.root.state() != "zoomed":
                self.root.geometry("700x380")
        else:
            self.queue_tree.pack(fill="both", expand=True)
            self.queue_toggle_btn.config(text=_t("تصغير القائمة"))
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
            self.update_status(_t("جاري تجهيز ffmpeg..."), 50)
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
                        raise RuntimeError(_t("ffmpeg.exe مش موجود في الملف المضمّن"))
                    with z.open(member) as src, open(tmp, "wb") as out:
                        shutil.copyfileobj(src, out)
            os.replace(tmp, dest)
            self.update_status(_t("ffmpeg جاهز — الدمج شغال"), 100)
        except Exception as e:
            self._log_error("bundled ffmpeg extract failed: " + str(e))
            threading.Thread(target=self._install_ffmpeg_worker, daemon=True).start()

    def _install_ffmpeg_async(self, ask=True, startup=False):
        """ينزّل ffmpeg مرة واحدة ويحطه في مجلد المستخدم — من غير أي خطوات يدوية.
        عند تشغيل البرنامج (startup) بيسكت خالص لو ffmpeg موجود."""
        if _find_ffmpeg():
            if startup or not ask:
                return
            messagebox.showinfo("Mini IDM", _t("ffmpeg موجود بالفعل والدمج شغال."))
            return
        bundled = self._bundled_ffmpeg_zip()
        if bundled:
            threading.Thread(target=self._extract_bundled_ffmpeg,
                             args=(bundled,), daemon=True).start()
            return
        if ask:
            ok = messagebox.askyesno(
                "Mini IDM",
                _t("الدمج (صوت + صورة بأعلى جودة) محتاج أداة مساعدة اسمها ffmpeg.\n"
                   "أنزّلها دلوقتي؟ حجمها حوالي 120 ميجا، مرة واحدة بس."))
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
                self.update_status(_t("جاري تنزيل ffmpeg... 0%"), 0)
                r = self._safe_request("GET", url, stream=True, timeout=30)
                try:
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
                                self.update_status(_t("جاري تنزيل ffmpeg... {pct}%", pct=pct), pct)
                finally:
                    try:
                        r.close()
                    except Exception:
                        pass
                self.update_status(_t("جاري فك الضغط..."), 95)
                with zipfile.ZipFile(tmp_zip) as z:
                    member = None
                    for name in z.namelist():
                        if name.lower().endswith("/bin/ffmpeg.exe"):
                            member = name
                            break
                    if member is None:
                        raise RuntimeError(_t("ffmpeg.exe مش موجود في الملف اللي نزل"))
                    with z.open(member) as src, open(dest, "wb") as out:
                        shutil.copyfileobj(src, out)
                try:
                    os.remove(tmp_zip)
                except Exception:
                    pass
                self.update_status(_t("ffmpeg اتنزّل — الدمج شغال دلوقتي"), 100)
                self.root.after(0, lambda: messagebox.showinfo(
                    "Mini IDM", _t("ffmpeg اتنزّل تمام. جرّب التحميل تاني.")))
                return
            except Exception as e:
                last_err = e
                continue
        self._log_error("ffmpeg download failed: " + str(last_err))
        self.update_status(_t("فشل تنزيل ffmpeg"), 0)
        self.root.after(0, lambda: messagebox.showerror(
            _t("خطأ"),
            _t("تعذر تنزيل ffmpeg.\nاتأكد من الإنترنت وجرّب تاني من قائمة الملف > تنزيل ffmpeg.")))

    # ===== تحديث yt-dlp في الخلفية =====
    YTDLP_REASONS = {
        "permission": "التحديث محتاج إذن كتابة في مجلد البرنامج — نزّل النسخة الجديدة يدويًا أو شغّل البرنامج كمسؤول",
        "corrupt": "ملف التحديث تالف",
        "nopkg": "ملف التحديث مش فيه yt_dlp",
        "copy": "تعذر تركيب التحديث",
        "network": "تعذر تنزيل التحديث — اتأكد من الإنترنت",
        "http": "السيرفر رفض تنزيل التحديث",
        "nolink": "مفيش لينك تحديث متاح",
        "incompatible": "الإصدار الجديد من yt-dlp مش بيشتغل على نسخة بايثون دي",
        "python": "الإصدار الجديد من yt-dlp محتاج نسخة بايثون أحدث",
    }

    def _ytdlp_status(self, text):
        try:
            self.update_status(text, 0)
        except Exception:
            pass

    def _ytdlp_reason_text(self, code):
        return _t(self.YTDLP_REASONS.get(code or "", "تعذر تحديث yt-dlp"))

    def _maybe_update_ytdlp_async(self, force=False):
        """يفحص تحديث yt-dlp في الخلفية — مرة واحدة في نفس الوقت."""
        if getattr(self, "_ytdlp_updating", False):
            return
        self._ytdlp_updating = True
        threading.Thread(target=self._ytdlp_update_worker, args=(force,),
                         daemon=True).start()

    def _ytdlp_update_worker(self, force=False):
        """الفحص والتحديث. ما بيبدأش وإحنا بنحمّل، وأي فشل بيسيب البرنامج شغال
        بالإصدار القديم زي ما هو."""
        try:
            try:
                last = float(getattr(self, "_ytdlp_checked_at", 0) or 0)
            except (TypeError, ValueError):
                last = 0.0
            if not force and (time.time() - last) < YTDLP_CHECK_INTERVAL:
                return
            idle_wait = int(getattr(self, "YTDLP_IDLE_WAIT", YTDLP_IDLE_WAIT) or 0)
            waited = 0
            while getattr(self, "_active_job", None) is not None and waited < idle_wait:
                time.sleep(5)
                waited += 5
            if getattr(self, "_active_job", None) is not None:
                return
            self._ytdlp_checked_at = time.time()
            try:
                self._save_window_state()
            except Exception:
                pass
            info = _ytdlp_release_info()
            version = str(info.get("version") or "")
            if not version:
                return
            current = _ytdlp_current_version()
            if not _needs_update(current, version):
                return
            if not _python_satisfies(info.get("requires_python")):
                # الإصدار الجديد محتاج بايثون أحدث — مش هنزّله أصلاً
                self._ytdlp_status(self._ytdlp_reason_text("python"))
                return
            if not info.get("wheel_url"):
                self._ytdlp_status(self._ytdlp_reason_text("nolink"))
                return
            self._ytdlp_status(_t("جاري تحديث yt-dlp..."))
            tmp = tempfile.mkdtemp(prefix="miniidm-ytdlp-dl-")
            try:
                wheel = os.path.join(tmp, "yt_dlp.whl")
                ok, why = _download_ytdlp_wheel(info["wheel_url"], wheel)
                if ok:
                    ok, why = _install_ytdlp_wheel(wheel, _ytdlp_update_dir())
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            if ok:
                _write_ytdlp_marker(version)
                self._ytdlp_status(_t(
                    "yt-dlp اتحدّث لـ {version} — هيتفعّل بعد إعادة تشغيل البرنامج",
                    version=version))
            else:
                self._ytdlp_status(_t("تعذر تحديث yt-dlp: {why}",
                                      why=self._ytdlp_reason_text(why)))
                if why == "permission":
                    self._ytdlp_warn_once()
        except Exception as e:
            try:
                self._log_error("ytdlp update failed: " + str(e))
            except Exception:
                pass
        finally:
            self._ytdlp_updating = False

    def _ytdlp_warn_once(self):
        """رسالة واضحة مرة واحدة لو التحديث محتاج إذن."""
        if getattr(self, "_ytdlp_warned", False):
            return
        self._ytdlp_warned = True
        try:
            self.root.after(0, lambda: messagebox.showwarning(
                "Mini IDM",
                _t("yt-dlp محتاج يتحدّث عشان يوتيوب يفضل شغال، ومجلد البرنامج مش بيسمح بالكتابة. شغّل البرنامج كمسؤول مرة واحدة، أو استخدم الملف ← تحديث yt-dlp الآن بعد ما تظبط الإذن.")))
        except Exception:
            pass

    # ===== تحديث البرنامج نفسه =====
    APP_UPDATE_REASONS = {
        "network": "تعذر الاتصال بسيرفر التحديث — اتأكد من الإنترنت",
        "http": "سيرفر التحديث رفض الطلب",
        "badurl": "لينك التحديث مش https أو من مصدر مش معروف",
        "nohash": "مفيش checksum للإصدار الجديد، فمش هنشغّل أي ملف مش متحقق منه",
        "hash": "الـsha256 مش مطابق — الملف اتشال ومش هيتشغّل",
        "toobig": "حجم التحديث أكبر من المسموح",
        "empty": "الملف اللي نزل فاضي",
        "missing": "ملف التحديث مش موجود",
        "run": "تعذر تشغيل المثبّت",
        "nosetup": "الإصدار الجديد مفيهوش ملف تثبيت",
    }

    def _app_update_status(self, text):
        try:
            self.update_status(text, 0)
        except Exception:
            pass

    def _app_update_reason_text(self, code):
        return _t(self.APP_UPDATE_REASONS.get(code or "", "تعذر تحديث البرنامج"))

    def _maybe_check_app_update_async(self, force=False):
        """يفحص تحديث البرنامج في الخلفية — مرة واحدة في نفس الوقت."""
        if getattr(self, "_app_update_busy", False):
            return
        self._app_update_busy = True
        threading.Thread(target=self._app_update_worker, args=(force,),
                         daemon=True).start()

    def _app_update_worker(self, force=False):
        """الفحص والتنزيل. ما بيبدأش وإحنا بنحمّل، وما بيشغّلش أي ملف قبل
        ما الهاش يطابق. أي فشل بيسيب البرنامج زي ما هو."""
        try:
            if not force and getattr(self, "_skip_updates", False):
                return
            try:
                last = float(getattr(self, "_app_update_checked_at", 0) or 0)
            except (TypeError, ValueError):
                last = 0.0
            if not force and (time.time() - last) < APP_UPDATE_INTERVAL:
                return
            idle_wait = int(getattr(self, "APP_UPDATE_IDLE_WAIT", APP_UPDATE_IDLE_WAIT) or 0)
            waited = 0
            while getattr(self, "_active_job", None) is not None and waited < idle_wait:
                time.sleep(5)
                waited += 5
            if getattr(self, "_active_job", None) is not None:
                return      # فيه تحميل شغال — ما بنعملش تحديث في نصه
            self._app_update_checked_at = time.time()
            try:
                self._save_window_state()
            except Exception:
                pass
            releases = _app_releases()
            if not releases:
                return      # الشبكة مش متاحة — ما بنقولش للمستخدم حاجة غلط
            release = _pick_release(
                releases, APP_VERSION,
                allow_prerelease=bool(getattr(self, "_prerelease_channel", False)))
            if not release:
                if force:
                    self._app_update_status(_t("أنت على أحدث إصدار ({version})",
                                               version=APP_VERSION))
                return
            version = str(release.get("version") or "")
            if _compare_versions(version, APP_VERSION) <= 0:
                return      # حماية إضافية: مافيش تنزيل لإصدار أقدم
            self._app_update_status(_t("في إصدار جديد {version} — بجيب الهاش...",
                                       version=version))
            asset = _pick_setup_asset(release.get("assets"), version)
            if not asset:
                self._app_update_status(self._app_update_reason_text("nosetup"))
                return
            url = str(asset.get("browser_download_url") or "")
            sha = _asset_sha256(asset, release)
            if not sha:
                # مفيش هاش = مفيش تنزيل ولا تشغيل
                self._app_update_status(self._app_update_reason_text("nohash"))
                return
            if os.name != "nt":
                # التثبيت على لينكس/ماك بإيد المستخدم — بنعرض اللينك بس
                self._app_update_offer_link(version, str(release.get("page") or ""), url)
                return
            self._app_update_status(_t("جاري تنزيل التحديث {version}...", version=version))
            tmp_dir = tempfile.mkdtemp(prefix="miniidm-update-")
            name = os.path.basename(str(asset.get("name") or "")) or "MiniIDM-Setup.exe"
            dest = os.path.join(tmp_dir, name)
            ok, why = _download_installer(url, dest, sha)
            if not ok:
                self._app_update_status(_t("تعذر تنزيل التحديث: {why}",
                                           why=self._app_update_reason_text(why)))
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return
            self._app_update_status(_t("التحديث {version} نزل والهاش مطابق",
                                       version=version))
            self._app_update_prompt_install(version, dest)
        except Exception as e:
            try:
                self._log_error("app update failed: " + str(e))
            except Exception:
                pass
        finally:
            self._app_update_busy = False

    def _app_update_offer_link(self, version, page, url):
        """على لينكس/ماك: مفيش تثبيت تلقائي — لينك التحميل وبس."""
        link = page or APP_RELEASE_PAGE

        def show():
            try:
                messagebox.showinfo(
                    "Mini IDM",
                    _t("في إصدار جديد {version}.\nالتحميل من هنا:\n{link}",
                       version=version, link=link))
            except Exception:
                pass

        try:
            self.root.after(0, show)
        except Exception:
            pass
        self._app_update_status(_t("في إصدار جديد {version} — نزّله من {link}",
                                   version=version, link=link))

    def _app_update_prompt_install(self, version, path):
        """بنسأل قبل التثبيت: التثبيت بيقفل البرنامج."""
        def ask():
            try:
                go = messagebox.askyesno(
                    "Mini IDM",
                    _t("التحديث {version} نزل والهاش مطابق.\nنقفل البرنامج ونثبّته دلوقتي؟",
                       version=version))
            except Exception:
                go = False
            if go:
                self._install_app_update(version, path)

        try:
            self.root.after(0, ask)
        except Exception:
            pass

    def _start_update_installer(self, path):
        """يشغّل التحديث بعد قفل البرنامج. بيرجع (True, "") أو (False, سبب)."""
        if not path or not os.path.isfile(path):
            return False, "missing"
        flags = _installer_flags(path)
        if os.name == "nt":
            # المثبّت بيستنى لحد ما البرنامج يقفل، وإلا ملف الـexe يبقى مقفول
            ok = _spawn_installer_helper(path, flags)
        else:
            ok, _why = _run_installer(path, flags)
        return (True, "") if ok else (False, "run")

    def _install_app_update(self, version, path):
        """يشغّل المثبّت بصمت ويقفل البرنامج. بيرجع True لو اتشغّل."""
        ok, why = self._start_update_installer(path)
        if not ok:
            self._app_update_status(_t("تعذر تحديث البرنامج: {why}",
                                       why=self._app_update_reason_text(why)))
            return False
        _write_app_update_marker(version)
        self._app_update_status(_t("جاري تثبيت التحديث {version}...", version=version))
        try:
            self.root.after(600, self._quit_app)
        except Exception:
            pass
        return True

    def _report_installed_update(self):
        """لو التحديث اللي اتركّب آخر مرة بقى هو الإصدار الشغال، نقول تم التثبيت."""
        marker = _read_app_update_marker()
        version = str((marker or {}).get("version") or "")
        if not version:
            return
        _clear_app_update_marker()
        if _compare_versions(APP_VERSION, version) == 0:
            self._app_update_status(_t("تم تثبيت التحديث {version} بنجاح", version=version))

    def _on_skip_updates_toggle(self):
        """«لا تسأل عن التحديثات»: بيوقف الفحص التلقائي (الفحص اليدوي شغال)."""
        try:
            self._skip_updates = bool(self._skip_updates_var.get())
        except Exception:
            self._skip_updates = False
        try:
            self._save_window_state()
        except Exception:
            pass

    def _on_prerelease_channel_toggle(self):
        """«قناة تجريبية»: يستقبل prerelease حتى لو فيه إصدار مستقر. الافتراضي مقفول."""
        try:
            self._prerelease_channel = bool(self._prerelease_var.get())
        except Exception:
            self._prerelease_channel = False
        try:
            self._save_window_state()
        except Exception:
            pass

    def _log_error(self, text):
        """يحفظ آخر خطأ في ملف في البيت، عشان يتبعت بسهولة لو حصلت مشكلة."""
        try:
            path = os.path.join(os.path.expanduser("~"), ".miniidm_error.log")
            with open(path, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + text + "\n")
        except Exception:
            pass

    def _state_path(self):
        return _state_file()

    def _load_window_state(self):
        return _load_state_file(self._state_path())

    def _collect_state(self):
        """كل اللي بيتحفظ في ملف الحالة: النافذة، الإعدادات، التوكن، والطابور.
        لو الواجهة مش متاحة (اختبارات مثلًا) بنكمل بقيم الملف القديم بدل ما نقع."""
        state = {}
        try:
            # Tk مش آمن من خيوط تانية، والحفظ بيحصل كمان من خيط التحميل.
            # فحجم النافذة بنقراه من الخيط الرئيسي بس، وغير كده بنسيب القيمة القديمة.
            if threading.current_thread() is not threading.main_thread():
                raise RuntimeError("not the UI thread")
            state["geometry"] = self.root.geometry()
            state["zoomed"] = self.root.state() == "zoomed"
        except Exception:
            previous = _load_state_file(self._state_path())
            state["geometry"] = previous.get("geometry")
            state["zoomed"] = bool(previous.get("zoomed"))
        state.update({
            "queue_visible": getattr(self, "queue_visible", True),
            "preferred_browser": getattr(self, "_preferred_browser", None),
            "parts": getattr(self, "_parts_value", 8),
            "speed_limit": getattr(self, "_speed_limit", 0),
            "language": _LANG,
            "api_token": getattr(self, "_api_token", None),
            "ytdlp_checked_at": getattr(self, "_ytdlp_checked_at", 0),
            "app_update_checked_at": getattr(self, "_app_update_checked_at", 0),
            "skip_updates": bool(getattr(self, "_skip_updates", False)),
            "prerelease_channel": bool(getattr(self, "_prerelease_channel", False)),
            "queue": self._queue_snapshot(),
        })
        return state

    def _save_window_state(self):
        """يحفظ كل حاجة مرة واحدة (كتابة ذرّية). بيتنادى من خيوط مختلفة،
        ففيه قفل عشان حفظتين ما يتلخبطوش."""
        try:
            lock = getattr(self, "_state_lock", None)
            if lock is None:
                lock = self._state_lock = threading.Lock()
            with lock:
                return _save_state_file(self._collect_state(), self._state_path())
        except Exception:
            return False

    def _apply_saved_state(self):
        saved = getattr(self, "_saved_state", None) or self._load_window_state()
        if not saved:
            return
        if saved.get("preferred_browser"):
            self._preferred_browser = saved["preferred_browser"]
        try:
            self._ytdlp_checked_at = float(saved.get("ytdlp_checked_at") or 0)
        except (TypeError, ValueError):
            self._ytdlp_checked_at = 0.0
        try:
            self._app_update_checked_at = float(saved.get("app_update_checked_at") or 0)
        except (TypeError, ValueError):
            self._app_update_checked_at = 0.0
        self._skip_updates = bool(saved.get("skip_updates"))
        try:
            if getattr(self, "_skip_updates_var", None) is not None:
                self._skip_updates_var.set(self._skip_updates)
        except Exception:
            pass
        self._prerelease_channel = bool(saved.get("prerelease_channel"))
        try:
            if getattr(self, "_prerelease_var", None) is not None:
                self._prerelease_var.set(self._prerelease_channel)
        except Exception:
            pass
        if saved.get("api_token"):
            # توكن الربط مع الإضافة (اتحفظ أول مرة من أول طلب جا من الإضافة)
            self._api_token = str(saved["api_token"]).strip() or None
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
            self.queue_toggle_btn.config(text=_t("تكبير القائمة"))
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
        # المهام اللي رجعت من آخر مرة تظهر في القايمة على طول
        try:
            self._refresh_queue_ui()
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
        self.update_status(_t("بلا حد للسرعة") if not mb
                           else _t("أقصى سرعة: {mb} ميجا/ث", mb=mb), 0)

    def _on_parts_changed(self, event=None):
        try:
            self._parts_value = int(self.parts_combo.get())
        except (TypeError, ValueError):
            self._parts_value = 8
        self._save_window_state()
        self.update_status(_t("عدد أجزاء التحميل: {n}", n=self._parts_value), 0)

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
        # زرار X بينزّل البرنامج جنب الساعة على طول من غير أي سؤال (زي IDM).
        # الخروج النهائي من: قايمة الملف > خروج نهائي، أو من أيقونة جنب الساعة.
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
            self.update_status(_t("مفيش تحميل شغال دلوقتي عشان يتوقف"), 0)
            return
        if job["status"] == "downloading":
            job["pause_event"].set()
            self.update_status(_t("جاري إيقاف التحميل..."), None)
        elif job["status"] == "waiting":
            job["status"] = "paused"
            self._set_job_status(job, "متوقف مؤقتاً")
            self._refresh_queue_ui()
        else:
            self.update_status(_t("التحميل ده مش شغال دلوقتي"), None)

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
            self.update_status(_t("مفيش تحميل متوقف عشان يكمّل"), 0)
            return
        if job["status"] in ("paused", "failed"):
            job["attempts"] = 0
            job["error"] = ""
            job["pause_event"].clear()
            job["status"] = "waiting"
            self._set_job_status(job, "في الانتظار")
            self._refresh_queue_ui()

    def retry_selected(self):
        self.resume_selected()

    def delete_selected(self):
        # من غير تحديد: يحذف التحميل الشغال حالياً، ولو مفيش يطلب تحديد صف
        job = self._selected_job() or self._active_job
        if not job:
            if not self.queue_visible:
                self.toggle_queue()
            self.update_status(_t("حدد التحميل من القايمة الأول وبعدين دوس حذف"), 0)
            return
        job["removed"] = True
        if job["status"] == "downloading":
            job["pause_event"].set()
        with self._queue_lock:
            self.jobs = [j for j in self.jobs if j is not job]
        self._refresh_queue_ui()
        self._queue_changed(force=True)
        self.update_status(_t("تم حذف التحميل من القايمة"), 0)

    def clear_finished(self):
        with self._queue_lock:
            before = len(self.jobs)
            self.jobs = [j for j in self.jobs
                         if j["status"] not in ("done", "failed")]
            removed = before - len(self.jobs)
        self._refresh_queue_ui()
        self._queue_changed(force=True)
        if removed:
            self.update_status(_t("تم مسح {n} من التحميلات المكتملة", n=removed), 0)
        else:
            self.update_status(_t("مفيش تحميلات مكتملة أو فاشلة عشان تتمسح"), 0)

    # --- جلب الجودات (أي موقع فيديو مدعوم) ---
    def _format_size(self, size):
        """يحوّل حجم بالبايت لنص عربي مختصر: 'حوالي 245 ميجا'."""
        if not size or size <= 0:
            return _t("الحجم غير معروف")
        if size >= 1024 * 1024:
            return _t("≈ {n:.0f} ميجا", n=size / 1024 / 1024)
        if size >= 1024:
            return _t("≈ {n:.0f} كيلو", n=size / 1024)
        return _t("≈ {n} بايت", n=size)

    def _fetch_format_options(self, url):
        """يجلب الجودات المتاحة مع الحجم التقريبي لكل جودة.
        يرجع (عنوان الفيديو، قايمة خيارات) وكل خيار (التسمية، كود الصيغة، نص الحجم)،
        أو (None, None) لو فشل الجلب — وأعلى جودة أول واحدة في القايمة."""
        try:
            ydl_opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
            ydl_opts.update(_ytdlp_impersonate())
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
                raise _last if _last is not None else RuntimeError(_t("تعذر جلب بيانات الفيديو"))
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
                label = _t("فيديو - {h}p", h=h)
                # اختيار صيغة فيديو وصوت متوافقة مع مشغل ويندوز وجميع الأجهزة
                code = (f"bestvideo[height<={h}][vcodec^=avc1]+bestaudio[ext=m4a]/"
                        f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
                        f"bestvideo[height<={h}]+bestaudio/best[height<={h}]")
                options.append((label, code, self._format_size(vsize + audio_size)))

            options.append((_t("صوت فقط (أفضل جودة)"), "bestaudio[ext=m4a]/bestaudio/best",
                            self._format_size(audio_size)))
            return info.get("title", ""), options
        except Exception as e:
            self._last_fetch_error = f"{type(e).__name__}: {e}"
            self._log_error("fetch qualities: " + self._last_fetch_error)
            return None, None

    def start_fetch_qualities(self):
        url = self.url_entry.get().strip()
        if not url:
            messagebox.showwarning(_t("تنبيه"), _t("الرجاء إدخال الرابط أولاً."))
            return
        if self._looks_like_direct_file(url):
            messagebox.showinfo(_t("معلومة"),
                                _t("هذا رابط ملف مباشر، يمكنك الضغط على (بدء التحميل) مباشرة."))
            return

        self.fetch_btn.config(state="disabled")
        self.update_status(_t("جاري جلب الجودات المتاحة..."), 0)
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
                self.update_status(_t("فشل في جلب الجودات"))
                self.root.after(
                    0, lambda: messagebox.showerror(
                        _t("خطأ"),
                        (_t("حدث خطأ أثناء جلب الجودات:\n"
                            "يوتيوب رفض الطلب. افتح كروم أو إيدج، سجّل دخول يوتيوب مرة واحدة، "
                            "واقفل المتصفح، وبعدين جرّب تاني.")
                         if _is_bot_check(self._last_fetch_error) else
                         _t("حدث خطأ أثناء جلب الجودات:\nتعذر الوصول للفيديو أو الموقع غير مدعوم"))
                        + (_t("\n\nالتفاصيل: ") + self._last_fetch_error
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
                self.update_status(_t("وصل رابط من المتصفح — دوس بدء التحميل"), 0)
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
            self.update_status(_t("تم جلب الجودات للفيديو: {title}...", title=title[:45]))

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
        win.title(_t("اختر جودة التحميل"))
        win.resizable(False, False)

        head = (_t("الفيديو: {title}", title=title[:60]) if title
                else _t("اختر جودة التحميل:"))
        ttk.Label(win, text=head, wraplength=420).pack(padx=15, pady=(12, 5), anchor=_anchor())
        ttk.Label(win, text=_t("الجودة (مع الحجم التقريبي):")).pack(padx=15, anchor=_anchor())

        var = tk.StringVar(value=options[0][0])
        for label, _code, size_text in options:
            ttk.Radiobutton(win, text=f"{label} — {size_text}",
                            variable=var, value=label).pack(padx=20, anchor=_anchor())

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
        ttk.Button(btns, text=_t("تحميل"), command=_confirm).pack(side="left", padx=5)
        ttk.Button(btns, text=_t("إلغاء"), command=_close).pack(side="left", padx=5)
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
                self.update_status(_t("تعذر جلب الجودات — جاري التحميل بأفضل جودة"), 0)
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
        self.update_status(_t("تمت الإضافة إلى الطابور: {label}", label=label), 0)

    # --- بدء التحميل (إضافة للطابور) ---
    def start_download(self):
        url = self.url_entry.get().strip()
        if not url:
            messagebox.showwarning(_t("تنبيه"), _t("الرجاء إدخال رابط التحميل."))
            return
        # الملف المباشر ملهوش جودة — يتحمل على طول
        if self._looks_like_direct_file(url):
            self._new_job(url)
            self.url_entry.delete(0, tk.END)
            self.update_status(_t("تمت الإضافة إلى الطابور"), 0)
            return
        # جودة مختارة بالفعل من "جلب الجودات" لنفس الرابط — نزّل على طول من غير سؤال
        quality_label = self.quality_combo.get()
        format_code = self.available_qualities.get(quality_label)
        if format_code is not None and self._qualities_url == url:
            self._new_job(url, quality_label, format_code)
            self.url_entry.delete(0, tk.END)
            self.update_status(_t("تمت الإضافة إلى الطابور"), 0)
            return
        # غير كده: نافذة اختيار الجودة زي IDM قبل ما التحميل يبدأ
        self.download_btn.config(state="disabled")
        self.update_status(_t("جاري جلب الجودات المتاحة..."), 0)
        threading.Thread(target=self._download_with_quality_dialog, args=(url,),
                         daemon=True).start()

    def _download_media(self, job):
        url = job["url"]
        # مسار الفيديو مش بيمر على _safe_request، فبنفحص العنوان هنا بنفس القواعد
        if self._url_is_internal(url):
            raise RuntimeError(_t(
                "الرابط ده على الشبكة الداخلية — البرنامج مش بينزّل منه "
                "لأسباب أمان", raw=True))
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
                kind = _t("الصوت") if info.get("vcodec") == "none" else _t("الفيديو")
                if total > 0:
                    percent = (downloaded / total) * 100
                    speed = d.get("_speed_str", "")
                    self._set_job_progress(
                        job, _t("جاري تحميل {kind}: {percent:.1f}% | السرعة: {speed}",
                                kind=kind, percent=percent, speed=speed), percent)
            elif d["status"] == "finished":
                # ملحوظة مهمة: دي بتتنده بعد كل ملف لوحده (الفيديو الأول وبعدين الصوت)،
                # مش معناها إن الدمج بدأ — فمنعملش حاجة هنا، والدمج الحقيقي
                # بيتعرف من pp_hook لما الـ Merger يبدأ فعلاً.
                # بنحتفظ بآخر ملف عشان ننقله لمجلد التصنيف بعد ما التحميل يخلص.
                fn = d.get("filename")
                if fn:
                    job["_last_file"] = fn

        def pp_hook(d):
            """يتنده لما معالج ما بعد التحميل يبدأ/يخلص — الدمج الحقيقي بس."""
            if d.get("postprocessor") == "Merger":
                if d.get("status") == "started":
                    self._merging = True
                    self._merge_start = time.time()
                    self._set_job_progress(job, _t("جاري دمج الصوت والصورة..."), 100)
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
                ydl_opts.update(_ytdlp_impersonate())
                _run_download(ydl_opts)
            else:
                # مفيش ffmpeg: جرّب النسخة الجاهزة (صوت+صورة في ملف واحد) بدون دمج
                if selected_label.startswith(_t("صوت فقط (أفضل جودة)")):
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
                ydl_opts.update(_ytdlp_impersonate())
                try:
                    _run_download(ydl_opts)
                except _Paused:
                    raise
                except Exception as _e:
                    if _is_bot_check(str(_e)):
                        raise RuntimeError(_t(
                            "يوتيوب رفض الطلب (Sign in to confirm you're not a bot).\n"
                            "افتح كروم أو إيدج، سجّل دخول يوتيوب، واقفل المتصفح، وبعدين جرّب تاني."
                        ))
                    raise RuntimeError(_t(
                        "مفيش ffmpeg مثبّت، والفيديو ده مفيهوش نسخة جاهزة (صوت+صورة مع بعض).\n"
                        "ثبّت ffmpeg من: Start > Mini IDM > Get ffmpeg"
                    ))
            # الفيديو/الصوت بيتنقل لمجلد التصنيف زي التحميلات المباشرة
            try:
                last_file = job.get("_last_file")
                if last_file and os.path.exists(last_file):
                    moved = self._move_to_category(last_file)
                    if moved:
                        job["saved_path"] = moved
            except Exception as e:
                self._log_error("video category move failed: " + str(e))
        finally:
            self._merging = False

    def _merge_status_loop(self, job=None):
        """يحدّث سطر الحالة كل ثانيتين بوقت الدمج المنقضي لحد ما الدمج يخلص."""
        while self._merging:
            elapsed = int(time.time() - self._merge_start)
            text = _t("جاري دمج الصوت والصورة... (مرّت {elapsed} ثانية)", elapsed=elapsed)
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
    def _head_or_probe(self, url, hdrs=None, job=None):
        """HEAD عادي؛ لو الموقع رفضه نجرب طلب صغير بـ Range.
        وبعض المواقع بتكذب في Content-Length بتاع HEAD (مثال حقيقي:
        raw.githubusercontent بيرجّع 2063 والملف الحقيقي 4777)، فبنتأكد
        بـ Range 0-0 وناخد الرقم الحقيقي من Content-Range.

        كل الطلبات بتمشي على _safe_request: مفيش عنوان داخلي، وكل تحويلة
        بتتفحص لوحدها، وIP اللي اتصلنا بيه بيتفحص بعد الاتصال."""
        hdrs = dict(hdrs or {})
        head = None
        try:
            h = self._safe_request("HEAD", url, headers=hdrs, timeout=20,
                                   allow_impersonate=True, job=job)
            if h.status_code < 400:
                head = h
        except Exception:
            head = None
        try:
            probe = self._safe_request("GET", url,
                                       headers=dict(hdrs, **{"Range": "bytes=0-0"}),
                                       stream=True, timeout=20,
                                       allow_impersonate=True, job=job)
            real_total = 0
            if probe.status_code == 206:
                m = re.search(r"/(\d+)\s*$",
                              (probe.headers.get("content-range") or "").strip())
                if m:
                    real_total = int(m.group(1))
            try:
                probe.close()
            except Exception:
                pass
            if real_total and (head is None
                               or int(head.headers.get("content-length") or 0) != real_total):
                class _P:
                    pass
                p = _P()
                p.headers = dict(head.headers) if head is not None else {}
                p.headers["content-length"] = str(real_total)
                p.headers.setdefault("accept-ranges", "bytes")
                p.status_code = 200
                return p
        except Exception:
            pass
        if head is not None:
            return head
        return self._safe_request("GET", url,
                                  headers=dict(hdrs, **{"Range": "bytes=0-0"}),
                                  stream=True, timeout=20,
                                  allow_impersonate=True, job=job)

    @staticmethod
    def _fmt_eta(seconds):
        try:
            seconds = int(max(0, seconds))
        except Exception:
            return "?"
        if seconds < 60:
            return _t("{seconds} ث", seconds=seconds)
        if seconds < 3600:
            return _t("{m}:{s:02d} د", m=seconds // 60, s=seconds % 60)
        return _t("{h}:{m:02d} س", h=seconds // 3600, m=(seconds % 3600) // 60)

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
            txt = _t("{prefix}{pct:.1f}% — {done:.1f}/{total:.1f} ميجا — {speed:.2f} ميجا/ث",
                     prefix=prefix, pct=pct, done=done / 1048576.0,
                     total=total / 1048576.0, speed=speed / 1048576.0)
            if speed > 0:
                txt += _t(" — باقي {eta}", eta=self._fmt_eta((total - done) / speed))
        else:
            pct = 0.0
            txt = _t("{prefix}{done:.1f} ميجا — {speed:.2f} ميجا/ث", prefix=prefix,
                     done=done / 1048576.0, speed=speed / 1048576.0)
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
            raise RuntimeError(_t("الملف ناقص: {got} من {total} بايت", got=got, total=total))
        if self._looks_binary(os.path.basename(filepath)) and self._is_html_bytes(part_path):
            for _p in (part_path, state_path):
                try:
                    os.remove(_p)
                except OSError:
                    pass
            raise RuntimeError(_t(
                "اللي نزل ده صفحة ويب مش الملف نفسه.\n"
                "افتح اللينك في المتصفح ودوس زرار التحميل، أو انسخ لينك الملف مباشرة."))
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
        self._set_job_status(job, "اكتمل")

    def _resolve_from_html(self, url, hdrs=None):
        """لو اللينك صفحة ويب، بندور جواها على لينك الملف الحقيقي ونرجّعه."""
        try:
            r = self._safe_request("GET", url, headers=dict(hdrs or {}), timeout=20,
                                   allow_impersonate=True)
            html = r.text[:500000]
            base = r.url
        except Exception:
            return None
        self._resolve_note = ""
        low = html[:4000].lower()
        if any(k in low for k in ("just a moment", "cf-chl", "cf-mitigated",
                                  "attention required", "checking your browser",
                                  "enable javascript and cookies",
                                  "verify you are human")):
            host = urllib.parse.urlparse(base).netloc or base
            self._resolve_note = _t(
                "الموقع بيعمل فحص حماية (زي Cloudflare) قبل ما يديك الملف، "
                "والبرنامج مش قادر يعدّيه لوحده.\n"
                "افتح اللينك في المتصفح، استنى الصفحة تفتح، وبعدين دوس زرار "
                "التحميل من الإضافة — كده الطلب بيخرج من المتصفح نفسه.",
                host=host)
        elif "captcha" in low or "are you a robot" in low:
            self._resolve_note = _t(
                "الموقع طالب تأكيد إنك مش روبوت قبل التحميل.\n"
                "افتح اللينك في المتصفح وعدّي التأكيد، وبعدين دوس زرار التحميل "
                "من الإضافة.")
        wanted = urllib.parse.unquote(url.split("?")[0].rstrip("/").split("/")[-1]).lower()
        cands = re.findall(r'href=["\']([^"\']+)["\']', html, re.I)
        best, best_score, ties = None, 0, 0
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
            name_only = urllib.parse.unquote(path.rstrip("/").split("/")[-1]).lower()
            # أيقونات ولوغوهات الصفحة مش ملفات تحميل — كانت بتخلي البرنامج
            # ينزّل fluidicon.png من صفحة GitHub بدل ما يقول إنها صفحة ويب
            if re.search(r"(favicon|fluidicon|apple-touch-icon|sprite|logo|avatar|"
                         r"placeholder|icon-\d)", name_only) or path.startswith("/assets/"):
                continue
            if path.endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")) \
                    and not re.search(r"\.(mp4|mkv|zip|rar|pdf|exe|iso)$",
                                      urllib.parse.unquote(url).lower()):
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
                best, best_score, ties = full, score, 1
            elif score == best_score and score >= 4:
                ties += 1
        # صفحة فيها أكتر من ملف بنفس القوة = مش واضح إيه المطلوب، فالأمان
        # إننا نرفض ونقول للمستخدم يفتح اللينك بنفسه بدل ما ننزّل الغلط.
        if best and best_score >= 4 and ties == 1:
            return best
        return None

    def _download_direct_file(self, job, num_threads=None):
        """تحميل ملف مباشر: أجزاء متوازية + ملف .part + تسجيل مكان كل جزء،
        فالاستكمال بعد الإيقاف بيكمّل من مكانه بدل ما يبدأ من الأول."""
        if num_threads is None:
            num_threads = self._parts_count()
        url = job["url"]
        job["_conn_note"] = ""
        # فحص تاني للعنوان لحظة بدء التحميل مش وقت الإضافة بس: الاسم ممكن
        # يكون اتغيّر بينهم (DNS rebinding).
        if self._url_is_internal(url):
            raise RuntimeError(_t(
                "الرابط ده على الشبكة الداخلية — البرنامج مش بينزّل منه "
                "لأسباب أمان", raw=True))
        hdrs = dict(job.get("headers") or {})
        hdrs.setdefault("User-Agent", BROWSER_UA)
        hdrs.setdefault("Accept", "*/*")
        head = self._head_or_probe(url, hdrs, job=job)
        code = int(getattr(head, "status_code", 200) or 200)
        if code in (401, 403, 429, 503):
            host = urllib.parse.urlparse(url).netloc or url
            why = {401: _t("محتاج تسجيل دخول"),
                   403: _t("الموقع رافض التحميل المباشر"),
                   429: _t("طلبات كتير على الموقع في وقت قصير"),
                   503: _t("الموقع واقع أو بيحمي نفسه")}[code]
            raise RuntimeError(_t(
                "{host} رجّع {code} — {why}.\n"
                "افتح اللينك في المتصفح ودوس زرار التحميل من الإضافة، "
                "لأن الطلب كده بيخرج من المتصفح ومعاه الكوكيز.",
                host=host, code=code, why=why))
        total = int(head.headers.get("content-length") or 0)
        ranges = (head.headers.get("accept-ranges") or "").lower()
        filename = self._direct_filename(url, head)
        if self._junk_name(filename):
            try:
                probe = self._safe_request("GET", url,
                                           headers=dict(hdrs, **{"Range": "bytes=0-0"}),
                                           stream=True, timeout=15, job=job)
                better = self._direct_filename(url, probe)
                probe.close()
                if not self._junk_name(better):
                    filename = better
            except Exception:
                pass
        ctype = (head.headers.get("content-type") or "").lower()
        # أي رد HTML هو صفحة ويب، حتى لو اللينك مفيهوش امتداد (ويكيبيديا مثلًا
        # كانت بتتحمّل كملف wikipedia.bin). الاستثناء الوحيد: ملف .html صريح.
        if "text/html" in ctype and not filename.lower().endswith((".html", ".htm")):
            hops = int(job.get("_resolve_hops") or 0)
            if hops < 3:
                real = self._resolve_from_html(url, hdrs)
                if real and real != url:
                    job["_resolve_hops"] = hops + 1
                    job["url"] = real
                    self._set_job_status(job, "لقيت لينك الملف جوه الصفحة — بحاول تاني")
                    return self._download_direct_file(job, num_threads)
            note = getattr(self, "_resolve_note", "")
            if note:
                raise RuntimeError(note)
            raise RuntimeError(_t(
                "اللينك ده صفحة ويب مش ملف مباشر.\n"
                "افتح اللينك في المتصفح ودوس زرار التحميل، أو انسخ لينك الملف نفسه."))

        filepath = os.path.join(self.save_path, filename)
        part_path = filepath + ".part"
        state_path = filepath + ".part.json"
        job["title"] = filename

        if os.path.exists(filepath) and not os.path.exists(part_path):
            if total > 0 and os.path.getsize(filepath) >= total:
                job["progress"] = 100.0
                self._set_job_status(job, "الملف موجود بالكامل")
                return

        if ranges != "bytes" or (total and total < 1024 * 1024):
            self._download_single_part(job, filepath, part_path, hdrs, total)
            return
        try:
            self._download_multi_part(job, filepath, part_path, state_path, hdrs,
                                      total, num_threads)
        except (_Paused, _Aborted):
            raise
        except (RuntimeError,) + NETWORK_ERRORS as e:
            # لو التحميل المتعدد فشل (الموقع بيرفض اتصالات كتير، أو مش بيدعم
            # Range فعلًا)، بنجرب اتصال واحد من الأول بدل ما نرمي فشل للمستخدم.
            self._set_job_status(job, "التحميل المتعدد فشل — بحاول باتصال واحد")
            for f in (part_path, state_path):
                try:
                    os.remove(f)
                except OSError:
                    pass
            if not (isinstance(e, RuntimeError) and str(e) == "no-range"):
                job["_multi_error"] = str(e)[:200]
            self._download_single_part(job, filepath, part_path, hdrs, total)

    def _download_single_part(self, job, filepath, part_path, hdrs, total):
        """خيط واحد، مع استكمال من .part لو موجود، وإعادة محاولة لو الاتصال قطع.

        الاتصال اللي بيقطع في نص الملف (RemoteDisconnected / ChunkedEncoding)
        كان بيرمي التحميل كله ويعيده من الأول. دلوقتي بنحاول تاني من نفس
        المكان اللي وقفنا عنده، ٣ مرات، وبعدها بس بنقول فشل."""
        start_from = os.path.getsize(part_path) if os.path.exists(part_path) else 0
        if total and start_from >= total:
            self._finish_part_file(job, filepath, part_path, part_path + ".json", total)
            return
        sess = self._make_session(job)
        done = start_from
        job["_speed"] = {"t0": time.time(), "b0": done, "ui": 0.0}
        window = {"bytes": 0, "t": time.time()}
        tries = 3
        for attempt in range(1, tries + 1):
            h = dict(hdrs)
            if done:
                h["Range"] = f"bytes={done}-"
            try:
                resp = self._safe_request("GET", job["url"], headers=h,
                                          stream=True, timeout=20, session=sess,
                                          job=job)
                if done and resp.status_code != 206:
                    done = 0
                    resp = self._safe_request("GET", job["url"], headers=hdrs,
                                              stream=True, timeout=20, session=sess,
                                              job=job)
                resp.raise_for_status()
                total = total or int(resp.headers.get("content-length") or 0)
                try:
                    with open(part_path, "ab" if done else "wb") as f:
                        for data in resp.iter_content(chunk_size=131072):
                            if job["pause_event"].is_set():
                                raise _Paused()
                            if not data:
                                continue
                            f.write(data)
                            done += len(data)
                            self._report_progress(job, done, total, _t("جاري التحميل: "))
                            self._throttle(window, len(data), self._speed_limit)
                finally:
                    resp.close()
                break
            except _Paused:
                raise
            except NETWORK_ERRORS as e:
                if attempt >= tries or job["pause_event"].is_set():
                    raise
                self._set_job_status(
                    job, "الاتصال قطع — بحاول تاني ({n}/{total})...",
                    n=attempt, total=tries)
                time.sleep(min(2 ** attempt, 6))
        # بعض السيرفرات بتعلن حجم أصغر من الملف الحقيقي (raw.githubusercontent
        # مثلًا بيقول 2063 والملف 4777). لو وصل أكتر من المعلن، يبقى الملف كامل
        # والحجم المعلن هو الغلط — نصدّق اللي وصل. النقص الحقيقي لسه بيفشل.
        if total and done > total:
            total = done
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
            return _t("الموقع رفض اتصالات زيادة — سايبينه على {n} اتصال", n=n)
        if state.get("stop_reason") != "no-gain":
            return ""
        mb = (state.get("max_speed") or state.get("best_speed") or 0.0) / 1048576.0
        return _t("الموقع مش بيدي أكتر من {mb:.2f} ميجا/ث — زيادة الاتصالات مش هتفيد "
                  "(ثبّتنا على {conns} اتصال)",
                  mb=mb, conns=state.get("best_conns"))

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
            self._set_job_status(job, "استكمال من {done:.1f} ميجا", done=already / 1048576.0)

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
            sess = self._make_session(job)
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
                            resp = self._safe_request(
                                "GET", job["url"],
                                headers=dict(hdrs, **{"Range": f"bytes={pos}-{end_byte}"}),
                                stream=True, timeout=20, session=sess, job=job)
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
                                            _t("تحميل متعدد ({n} اتصال): ",
                                               n=conns["limit"]))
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
                        except (RuntimeError, requests.exceptions.RequestException) as e:
                            # قطع الاتصال (RemoteDisconnected / رد ناقص) مش سبب
                            # كفاية لضرب التحميل كله — بنعيد الجزء ده من مكانه.
                            if isinstance(e, RuntimeError) and str(e) == "no-range":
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
                raise RuntimeError(_t("اتصالات التحميل ما قفلتش في الوقت المناسب"))
        finally:
            self._save_part_state(state_path, job["url"], total, segs)

        exc = abort.get("exc")
        if isinstance(exc, RuntimeError) and str(exc) == "no-range":
            self._set_job_progress(
                job, _t("السيرفر لا يدعم التحميل المتعدد — تحويل للتحميل العادي"), 0)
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
    _me = DownloadManagerApp._instance_id()
    _other = _data.get("instance") or ""
    if _me and _other and _me != _other:
        return False
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/show" % DownloadManagerApp.EXTENSION_PORT,
                               timeout=1.5).read()
    except Exception:
        pass
    return True


if __name__ == "__main__":
    # نسخة مساعدة من التحديث: تستنى البرنامج يقفل، تشغّل المثبّت، وتخرج
    if _apply_update_from_args(sys.argv[1:]):
        sys.exit(0)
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
    # تحديث yt-dlp في الخلفية (مرة كل 12 ساعة، وما بيبدأش وإحنا بنحمّل)
    root.after(4000, lambda: app._maybe_update_ytdlp_async())
    # فحص تحديث البرنامج نفسه في الخلفية (مرة كل 24 ساعة، بعد ما البرنامج يستقر)
    root.after(20000, lambda: app._maybe_check_app_update_async())
    root.mainloop()
