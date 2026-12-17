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

  // طلبات الـ content script بتيجي هنا: بنبعتها للبرنامج من أصل الإضافة
  // نفسه (مش من الصفحة) عشان مفيش preflight ولا CORS، وكود الربط يفضل شغال.
  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (!msg || msg.type !== "miniidm-call" || typeof msg.path !== "string") return;
    if (msg.path[0] !== "/") { sendResponse({ status: 0, ok: false, message: "" }); return; }
    (async () => {
      try {
        const res = await fetch(API + msg.path, {
          headers: { "X-MiniIDM-Token": await apiToken() }
        });
        let data = {};
        try { data = await res.json(); } catch (e) {}
        sendResponse({ status: res.status, ok: !!data.ok, message: data.message || "" });
      } catch (e) {
        sendResponse({ status: 0, ok: false, message: "" });
      }
    })();
    return true;
  });

  chrome.downloads.onCreated.addListener(async (item) => {
    if (!isDownloadItem(item)) return;
    if (!(await appRunning())) return; // البرنامج مقفول — المتصفح يكمّل عادي
    const url = item.finalUrl || item.url;
    if (!(await forwardToApp(url))) return; // البرنامج ما استقبلش — سيب تحميل المتصفح
    try { await chrome.downloads.cancel(item.id); } catch (e) {}
    try { await chrome.downloads.erase({ id: item.id }); } catch (e) {}
  });
})();
