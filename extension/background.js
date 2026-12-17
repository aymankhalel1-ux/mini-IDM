// Mini IDM — background service worker: اعتراض تلقائي لتحميلات المتصفح
// زي IDM و Neat Download Manager: أول ما المتصفح يبدأ تحميل ملف، الإضافة
// تلغي تحميل المتصفح وتبعت الرابط لبرنامج Mini IDM على جهازك.
// الرابط دايماً بيروح عن طريق /open: نافذة البرنامج بتتفتح قدامك فوق كل
// النوافذ والرابط بيتحط في الخانة، وتدوس "بدء التحميل" بنفسك — زي اليوتيوب
// بالظبط (وفيديو: تختار الجودة الأول من القايمة). مفيش تحميل أوتوماتيك.
// - البرنامج مقفول؟ المتصفح بيكمّل التحميل عادي من غير أي اعتراض.
// - تحميل بدأته إضافة تانية (IDM مثلاً) مش بنعترضه.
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
                     ".zip", ".rar", ".7z", ".exe", ".msi", ".apk", ".pdf", ".iso",
                     ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
                     ".jpg", ".jpeg", ".png", ".gif", ".webp",
                     ".flac", ".wav", ".ogg", ".torrent"];
  const BINARY_MIMES = ["video/", "audio/", "application/zip",
                        "application/x-rar-compressed", "application/x-7z-compressed",
                        "application/x-msdownload", "application/octet-stream"];

  const BYPASS_HOSTS = ["store.steampowered.com",
                        "chrome.google.com", "addons.mozilla.org"];
  function isBypassed(u) {
    try {
      const h = new URL(u).hostname.toLowerCase();
      return BYPASS_HOSTS.some((b) => h === b || h.endsWith("." + b));
    } catch (e) { return false; }
  }

  function isFileUrl(url) {
    if (!url) return false;
    if (!url.startsWith("http://") && !url.startsWith("https://")) return false;
    const clean = url.split("?")[0].split("#")[0].toLowerCase();
    return FILE_EXTS.some((ext) => clean.endsWith(ext));
  }

  function isDownloadItem(item) {
    if (isBypassed(item.finalUrl || item.url || "")) return false;
    if (!item || item.byExtensionId) return false; // تحميل بدأته إضافة تانية — سيبه
    const url = item.finalUrl || item.url || "";
    if (isFileUrl(url)) return true;
    if (item.filename && isFileUrl("http://x/" + item.filename)) return true;
    const mime = (item.mime || "").toLowerCase();
    if (mime && BINARY_MIMES.some((m) => mime.startsWith(m))) return true;
    return false;
  }

  async function appRunning() {
    try {
      const res = await fetch(API + "/ping", { signal: AbortSignal.timeout(2000) });
      const data = await res.json();
      return !!data.ok;
    } catch (e) {
      return false;
    }
  }

  async function forwardToApp(url) {
    // دايماً /open: البرنامج يتفتح قدامك والرابط يتحط في الخانة، وتدوس
    // "بدء التحميل" بنفسك — زي اليوتيوب بالظبط (ملف مباشر أو فيديو).
    try {
      const res = await fetch(API + "/open?url=" + encodeURIComponent(url) +
            "&ua=" + encodeURIComponent(navigator.userAgent),
            { headers: { "X-MiniIDM-Token": await apiToken() } });
      if (res.status === 401) {
        try {
          await chrome.action.setBadgeText({ text: "!" });
          await chrome.action.setBadgeBackgroundColor({ color: "#c0392b" });
        } catch (e) {}
        return false;
      }
      const data = await res.json();
      return !!data.ok;
    } catch (e) {
      return false;
    }
  }

  // ── زرار يوتيوب التلقائي (2.1) ─────────────────────────────────────
  // صلاحية يوتيوب اختيارية: المستخدم بيدوس زرار في نافذة الإضافة مرة واحدة،
  // وبعدها بنسجّل content script ليوتيوب — من غير أي صلاحية وقت التثبيت.
  // السكريبت المسجّل بيتشغّل مع كل تحميل لصفحة يوتيوب، وبنشيله لو الصلاحية اتشالت.
  const YT_ORIGINS = ["https://*.youtube.com/*"];
  const YT_SCRIPT_ID = "mini-idm-youtube";
  const YT_SCRIPT = {
    id: YT_SCRIPT_ID,
    matches: YT_ORIGINS,
    js: ["content.js"],
    runAt: "document_idle",
    allFrames: false
  };

  async function hasYouTubePermission() {
    try {
      return await chrome.permissions.contains({ origins: YT_ORIGINS });
    } catch (e) { return false; }
  }

  async function registeredYouTubeScript() {
    try {
      const reg = await chrome.scripting.getRegisteredContentScripts({ ids: [YT_SCRIPT_ID] });
      return reg.length > 0;
    } catch (e) { return false; }
  }

  // بنزامن التسجيل مع الصلاحية: موجودة = مسجّل، مش موجودة = مش مسجّل
  async function syncYouTubeScript() {
    const granted = await hasYouTubePermission();
    const isRegistered = await registeredYouTubeScript();
    if (!granted) {
      if (!isRegistered) return;
      try { await chrome.scripting.unregisterContentScripts({ ids: [YT_SCRIPT_ID] }); } catch (e) {}
      return;
    }
    if (isRegistered) {
      // مسجّل بالفعل — نحدّثه لو الملف اتغيّر في نسخة جديدة
      try { await chrome.scripting.updateContentScripts([YT_SCRIPT]); } catch (e) {}
      return;
    }
    try {
      await chrome.scripting.registerContentScripts([YT_SCRIPT]);
    } catch (e) {
      // ممكن يكون اتسجّل في نفس اللحظة من نداء تاني — مش مشكلة
      return;
    }
    // التابات المفتوحة على يوتيوب دلوقتي: السكريبت المسجّل بيشتغل مع أول
    // تحميل للصفحة، فبنحقنه فيها فورًا عشان الزرار يظهر من غير ريفريش
    try {
      const tabs = await chrome.tabs.query({ url: YT_ORIGINS });
      for (const tab of tabs) {
        if (!tab.id) continue;
        try {
          await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
        } catch (e) {}
      }
    } catch (e) {}
  }

  chrome.runtime.onInstalled.addListener(() => { syncYouTubeScript(); });
  chrome.runtime.onStartup.addListener(() => { syncYouTubeScript(); });
  chrome.permissions.onAdded.addListener(() => { syncYouTubeScript(); });
  chrome.permissions.onRemoved.addListener(() => { syncYouTubeScript(); });
  syncYouTubeScript();

  chrome.downloads.onCreated.addListener(async (item) => {
    if (!isDownloadItem(item)) return;
    if (!(await appRunning())) return; // البرنامج مقفول — المتصفح يكمّل عادي
    const url = item.finalUrl || item.url;
    if (!(await forwardToApp(url))) return; // البرنامج ما استقبلش — سيب تحميل المتصفح
    try { await chrome.downloads.cancel(item.id); } catch (e) {}
    try { await chrome.downloads.erase({ id: item.id }); } catch (e) {}
  });
})();
