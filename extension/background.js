// Mini IDM — background service worker: اعتراض تلقائي لتحميلات المتصفح
// زي IDM و Neat Download Manager: أول ما المتصفح يبدأ تحميل ملف، الإضافة
// تلغي تحميل المتصفح وتبعت الرابط لبرنامج Mini IDM على جهازك.
// الرابط دايماً بيروح عن طريق /open: نافذة البرنامج بتتفتح قدامك فوق كل
// النوافذ والرابط بيتحط في الخانة، وتدوس "بدء التحميل" بنفسك — زي اليوتيوب
// بالظبط (وفيديو: تختار الجودة الأول من القايمة). مفيش تحميل أوتوماتيك.
// - البرنامج مقفول؟ المتصفح بيكمّل التحميل عادي من غير أي اعتراض.
// - تحميل بدأته إضافة تانية (IDM مثلاً) مش بنعترضه.
importScripts("token.js");

(function () {
  const API = "http://127.0.0.1:8765";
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

  // زي IDM: بناخد أي تحميل المتصفح يبدأه، مش بس اللي امتداده معروف.
  // egydead وغيره بينزّلوا من لينكات زي /download?id=123 من غير امتداد،
  // والامتداد بيبان بعد ما التحميل يبدأ — الشرط القديم كان بيسيبها لكروم.
  function isDownloadItem(item) {
    if (!item) return false;
    const url = item.finalUrl || item.url || "";
    if (isBypassed(url)) return false;
    if (item.byExtensionId) return false;      // تحميل بدأته إضافة تانية — سيبه
    if (!url.startsWith("http://") && !url.startsWith("https://")) return false;
    // «حفظ الصفحة» مش تحميل ملف — نسيبه لكروم
    const mime = (item.mime || "").toLowerCase();
    const name = (item.filename || "").toLowerCase();
    if (mime.startsWith("text/html") || /\.(html?|mht)$/.test(name)) return false;
    return true;
  }

  // كل طلب للبرنامج بياخد توكن الربط (3.0). البرنامج بيقبل أول توكن ويحفظه،
  // وبيرفض أي توكن تاني — عشان مايبقاش أي سكربت محلي يقدر يتحكم فيه.
  async function authHeaders() {
    const token = await miniidmToken();
    return { "X-MiniIDM-Token": token };
  }

  async function appRunning() {
    // /ping من غير توكن (بس البرنامج بيرفض طلبات صفحات الويب بـ Origin)
    try {
      const res = await fetch(API + "/ping", { signal: AbortSignal.timeout(2000) });
      const data = await res.json();
      return !!data.ok;
    } catch (e) {
      return false;
    }
  }

  async function forwardToApp(url) {
    // /add هو اللي بيقرر: ملف مباشر → يتحط في الطابور وينزل على طول (زي IDM)،
    // وفيديو → البرنامج يفتح نافذته وتختار الجودة وتدوس بدء.
    try {
      const res = await fetch(API + "/add?url=" + encodeURIComponent(url) +
            "&ua=" + encodeURIComponent(navigator.userAgent),
            { headers: await authHeaders() });
      const data = await res.json();
      return !!data.ok;
    } catch (e) {
      return false;
    }
  }

  // طلبات الـ content script بتيجي هنا: بنبعتها للبرنامج من أصل الإضافة
  // نفسه (مش من الصفحة) — البرنامج بيقبل طلبات الإضافة بس ويرفض طلبات الصفحات.
  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (!msg || msg.type !== "miniidm-call" || typeof msg.path !== "string") return;
    if (msg.path[0] !== "/") { sendResponse({ status: 0, ok: false, message: "" }); return; }
    (async () => {
      try {
        const res = await fetch(API + msg.path, { headers: await authHeaders() });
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
