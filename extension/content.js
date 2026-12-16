// Mini IDM — content script: زرار تحميل فوق الفيديوهات وروابط الملفات
// بيبعت الرابط لبرنامج Mini IDM اللي شغال على جهازك (http://127.0.0.1:8765)
// زرار الفيديو: بيبعت الرابط بس للبرنامج، والبرنامج بيفتح نافذته قدامك عشان
// تختار الجودة وتدوس بدء التحميل — من غير تحميل أوتوماتيك.
// زرار رابط الملف المباشر: بيتضاف للطابور على طول (الملف ملهوش جودة).
(function () {
  const API = "http://127.0.0.1:8765";
  // كود الربط: البرنامج بيطلبه مع كل طلب. بيتحفظ مرة واحدة في المتصفح.
  async function apiToken() {
    try {
      const got = await chrome.storage.local.get("apiToken");
      return got.apiToken || "";
    } catch (e) { return ""; }
  }

  const FILE_EXTS = [".mp4", ".mp3", ".mkv", ".webm", ".avi", ".mov",
                     ".zip", ".rar", ".7z", ".exe", ".msi", ".apk", ".pdf", ".iso"];

  // مواقع التحميل بتاعتها معتمدة على كوكيز/توكنز المتصفح — بنسيبها للمتصفح
  const BYPASS_HOSTS = ["store.steampowered.com",
                        "chrome.google.com", "addons.mozilla.org"];
  function isBypassed(u) {
    try {
      const h = new URL(u, location.href).hostname.toLowerCase();
      return BYPASS_HOSTS.some((b) => h === b || h.endsWith("." + b));
    } catch (e) { return false; }
  }

  function isFileLink(href) {
    if (!href) return false;
    const clean = href.split("?")[0].split("#")[0].toLowerCase();
    return FILE_EXTS.some((ext) => clean.endsWith(ext));
  }

  function showToast(text, ok) {
    let toast = document.getElementById("mini-idm-toast");
    if (!toast) {
      toast = document.createElement("div");
      toast.id = "mini-idm-toast";
      toast.style.cssText = "position:fixed;bottom:20px;left:20px;z-index:2147483647;"
        + "background:#222;color:#fff;padding:10px 16px;border-radius:8px;"
        + "font-size:14px;font-family:sans-serif;box-shadow:0 2px 12px rgba(0,0,0,.4);direction:rtl;";
      document.body.appendChild(toast);
    }
    toast.style.background = ok === false ? "#b00020" : "#222";
    toast.textContent = text;
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => toast.remove(), 3500);
  }

  async function sendToApp(url, label) {
    try {
      const res = await fetch(API + "/add?url=" + encodeURIComponent(url) +
        "&referer=" + encodeURIComponent(document.referrer || location.href) +
        "&ua=" + encodeURIComponent(navigator.userAgent),
        { headers: { "X-MiniIDM-Token": await apiToken() } });
      if (res.status === 401) { showToast("الإضافة مش مربوطة بالبرنامج — افتح البرنامج واكتب كود الربط في الإضافة", false); return; }
      const data = await res.json();
      if (data.ok) {
        // البرنامج بيبعت رسالة مناسبة: إضافة مباشرة للملفات
        showToast(data.message || ("⬇ تمت الإضافة إلى Mini IDM" + (label ? " — " + label : "") + " ✅"));
      } else {
        showToast(data.message || "تعذرت الإضافة", false);
      }
    } catch (e) {
      showToast("افتح برنامج Mini IDM الأول، وبعدين جرّب تاني", false);
    }
  }

  // زرار الفيديو: الرابط بس يروح للبرنامج، والبرنامج بيفتح نافذته قدامك
  // عشان تختار الجودة وتدوس بدء التحميل — من غير تحميل أوتوماتيك
  async function openInApp(url) {
    try {
      const res = await fetch(API + "/open?url=" + encodeURIComponent(url) +
        "&referer=" + encodeURIComponent(document.referrer || location.href) +
        "&ua=" + encodeURIComponent(navigator.userAgent),
        { headers: { "X-MiniIDM-Token": await apiToken() } });
      if (res.status === 401) { showToast("الإضافة مش مربوطة بالبرنامج — افتح البرنامج واكتب كود الربط في الإضافة", false); return; }
      const data = await res.json();
      showToast(data.message || "تم إرسال الرابط إلى البرنامج ✅", data.ok !== false);
    } catch (e) {
      showToast("افتح برنامج Mini IDM الأول، وبعدين جرّب تاني", false);
    }
  }

  function pageVideoUrl(video) {
    const host = location.hostname;
    // يوتيوب: رابط الفيديو نفسه مش رابط تحميل، فبنبعت رابط الصفحة والبرنامج يفحصه
    if (host.includes("youtube.com") || host.includes("youtu.be")) return location.href;
    const src = video.currentSrc || video.src || "";
    if (src && src.startsWith("http")) return src;
    const source = video.querySelector("source");
    if (source && source.src && source.src.startsWith("http")) return source.src;
    // صفحات الأفلام: البرنامج يفحص الصفحة نفسها بأداة الفيديو
    return location.href;
  }

  // زرار عائم واحد يظهر فوق الفيديو اللي الماوس عليه (زي IDM)
  let floatBtn = null;
  let currentVideo = null;
  let hideTimer = null;

  function ensureFloatBtn() {
    if (floatBtn) return floatBtn;
    floatBtn = document.createElement("button");
    floatBtn.textContent = "⬇ تحميل بـ Mini IDM";
    floatBtn.style.cssText = "position:fixed;z-index:2147483647;background:#1a73e8;color:#fff;"
      + "border:0;border-radius:6px;padding:6px 12px;font-size:13px;font-family:sans-serif;"
      + "cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.35);display:none;";
    floatBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (currentVideo) openInApp(pageVideoUrl(currentVideo));
    });
    floatBtn.addEventListener("mouseenter", () => clearTimeout(hideTimer));
    floatBtn.addEventListener("mouseleave", scheduleHide);
    document.body.appendChild(floatBtn);
    return floatBtn;
  }

  function scheduleHide() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => { if (floatBtn) floatBtn.style.display = "none"; }, 400);
  }

  function showForVideo(video) {
    currentVideo = video;
    const btn = ensureFloatBtn();
    const r = video.getBoundingClientRect();
    if (r.width < 120 || r.height < 60) return; // فيديو صغير أو مخفي — سيبه
    btn.style.top = Math.max(8, r.top + 8) + "px";
    btn.style.left = Math.max(8, r.left + 8) + "px";
    btn.style.display = "block";
    clearTimeout(hideTimer);
  }

  function watchVideo(video) {
    if (video._miniIdmWatched) return;
    video._miniIdmWatched = true;
    video.addEventListener("mouseenter", () => showForVideo(video));
    video.addEventListener("mouseleave", scheduleHide);
  }

  function watchFileLink(a) {
    if (a._miniIdmWatched) return;
    a._miniIdmWatched = true;
    const btn = document.createElement("button");
    btn.textContent = "⬇";
    btn.title = "تحميل بـ Mini IDM";
    btn.style.cssText = "margin:0 4px;padding:0 6px;font-size:12px;cursor:pointer;"
      + "background:#1a73e8;color:#fff;border:0;border-radius:4px;vertical-align:middle;";
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      sendToApp(a.href, "ملف");
    });
    a.after(btn);
  }

  function isDownloadText(text) {
    return /تحميل|تنزيل|download/i.test(text || "");
  }

  // رابط "تحميل" مش ملف مباشر (صفحة تحميل، رابط مختصر، زرار تحويل):
  // زرار ⬇ يبعت الرابط للبرنامج عشان يفحصه (جودات لو فيديو، أو تحميل مباشر)
  function watchDownloadLink(a) {
    if (a._miniIdmWatched) return;
    if (!a.getClientRects().length) return; // مخفي — سيبه
    a._miniIdmWatched = true;
    const btn = document.createElement("button");
    btn.textContent = "⬇";
    btn.title = "تحميل بـ Mini IDM";
    btn.style.cssText = "margin:0 4px;padding:0 6px;font-size:12px;cursor:pointer;"
      + "background:#1a73e8;color:#fff;border:0;border-radius:4px;vertical-align:middle;";
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      openInApp(a.href);
    });
    a.after(btn);
  }

  // زرار "تحميل" نفسه (مش رابط): الزرار بيشتغل بجافاسكربت فمفيش رابط ناخده،
  // فالـ ⬇ اللي جنبه بيبعت رابط الصفحة الحالية للبرنامج عشان يفحصها
  function watchDownloadButton(el) {
    if (el._miniIdmWatched) return;
    if (!el.getClientRects().length) return; // مخفي — سيبه
    el._miniIdmWatched = true;
    const btn = document.createElement("button");
    btn.textContent = "⬇";
    btn.title = "تحميل بـ Mini IDM";
    btn.style.cssText = "margin:0 4px;padding:0 6px;font-size:12px;cursor:pointer;"
      + "background:#1a73e8;color:#fff;border:0;border-radius:4px;vertical-align:middle;";
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      openInApp(location.href);
    });
    el.after(btn);
  }

  function scan() {
    document.querySelectorAll("video").forEach(watchVideo);
    document.querySelectorAll("a[href]").forEach((a) => {
      if (isFileLink(a.href)) watchFileLink(a);
      else if (isDownloadText(a.textContent) || isDownloadText(a.href)
               || isDownloadText(a.title)) watchDownloadLink(a);
    });
    document.querySelectorAll("button").forEach((b) => {
      if (isDownloadText(b.textContent)) watchDownloadButton(b);
    });
  }

  // اعتراض الضغط على لينك ملف: نمنع كروم يبدأ تحميل (اللي كان بيشتغل مع البرنامج
  // في نفس الوقت)، ونسلّم الرابط للبرنامج لوحده.
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0) return;
    const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
    if (!a) return;
    const href = a.href || "";
    if (!isFileLink(href) && !a.hasAttribute("download")) return;
    if (href.startsWith("blob:") || href.startsWith("data:")) return;
    if (isBypassed(href)) return;
    e.preventDefault();
    e.stopPropagation();
    // بنسلم الرابط للبرنامج بس (من غير تحميل أوتوماتيك) — انت اللي تدوس بدء التحميل
    openInApp(href);
  }, true);

  scan();
  // الصفحات بتحمّل فيديوهاتها متأخر (يوتيوب وغيره)، فبنعيد الفحص مع أي تغيير
  let scanTimer = null;
  new MutationObserver(() => {
    clearTimeout(scanTimer);
    scanTimer = setTimeout(scan, 800);
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
