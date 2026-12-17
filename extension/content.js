// Mini IDM — content script: زرار تحميل فوق الفيديوهات وروابط الملفات
// بيبعت الرابط لبرنامج Mini IDM اللي شغال على جهازك (http://127.0.0.1:8765)
// زرار الفيديو: بيبعت الرابط بس للبرنامج، والبرنامج بيفتح نافذته قدامك عشان
// تختار الجودة وتدوس بدء التحميل — من غير تحميل أوتوماتيك.
// زرار رابط الملف المباشر: بيتضاف للطابور على طول (الملف ملهوش جودة).
(function () {
  // لو السكريبت اتحقن مرتين (يدوي + تلقائي على يوتيوب) ما نعملش نسختين
  if (window.__miniIdmContentLoaded) return;
  window.__miniIdmContentLoaded = true;

  const API = "http://127.0.0.1:8765";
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

  // كل الطلبات بتروح عن طريق الـ background مش من الصفحة نفسها:
  // البرنامج بيرفض أي طلب جاي من صفحة ويب (بيعرفها من الـ Origin)، وبيقبل
  // طلبات الإضافة بس. الـ background بيبعت من أصل الإضافة نفسه.
  async function callApp(path) {
    try {
      const res = await chrome.runtime.sendMessage({ type: "miniidm-call", path: path });
      return res || { status: 0, ok: false, message: "" };
    } catch (e) {
      return { status: 0, ok: false, message: "" };
    }
  }

  async function sendToApp(url, label) {
    const data = await callApp("/add?url=" + encodeURIComponent(url) +
      "&referer=" + encodeURIComponent(document.referrer || location.href) +
      "&ua=" + encodeURIComponent(navigator.userAgent));
    if (!data.status) { showToast("افتح برنامج Mini IDM الأول، وبعدين جرّب تاني", false); return; }
    if (data.ok) {
      showToast(data.message || ("⬇ تمت الإضافة إلى Mini IDM" + (label ? " — " + label : "") + " ✅"));
    } else {
      showToast(data.message || "تعذرت الإضافة", false);
    }
  }

  // زرار الفيديو: الرابط بس يروح للبرنامج، والبرنامج بيفتح نافذته قدامك
  // عشان تختار الجودة وتدوس بدء التحميل — من غير تحميل أوتوماتيك
  async function openInApp(url) {
    const data = await callApp("/open?url=" + encodeURIComponent(url) +
      "&referer=" + encodeURIComponent(document.referrer || location.href) +
      "&ua=" + encodeURIComponent(navigator.userAgent));
    if (!data.status) { showToast("افتح برنامج Mini IDM الأول، وبعدين جرّب تاني", false); return; }
    showToast(data.message || "تم إرسال الرابط إلى البرنامج ✅", data.ok !== false);
  }

  function isYouTubeHost() {
    const h = location.hostname.toLowerCase();
    return h === "youtube.com" || h.endsWith(".youtube.com")
      || h === "youtu.be" || h.endsWith(".youtu.be");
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

  // زرار عائم واحد يظهر فوق الفيديو اللي الماوس جواه (زي IDM)
  // يوتيوب بيحط طبقات شفافة فوق الفيديو، فحدث mouseenter على عنصر <video>
  // نفسه ما بيوصلش خالص. فبدل ما نستنى الحدث ده، بنتابع مكان الماوس وبنشوف
  // هو جوه مستطيل أي فيديو ظاهر ولا لأ — الطريقة دي بتعدّي الطبقات.
  let floatBtn = null;
  let currentVideo = null;
  let hideTimer = null;
  let lastCheck = 0;
  let checkTimer = null;
  const pointer = { x: -1, y: -1, inWindow: false };

  function ensureFloatBtn() {
    if (floatBtn) return floatBtn;
    floatBtn = document.createElement("button");
    floatBtn._miniIdmOwn = true;   // زرارنا إحنا — الفحص بيتخطاه
    floatBtn.setAttribute("aria-label", "تحميل بـ Mini IDM");
    floatBtn.innerHTML =
      '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true">'
      + '<path d="M12 3v11" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/>'
      + '<path d="M7 10.4 L12 15.4 L17 10.4" stroke="#fff" stroke-width="2.6"'
      + ' stroke-linecap="round" stroke-linejoin="round"/>'
      + '<path d="M5 20h14" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/>'
      + '</svg><span class="mini-idm-label">تحميل بـ Mini IDM</span>';
    // دايرة واضحة وهي واقفة، وبتتوسّع لكبسولة بالكلام لما الماوس يقرب منها
    floatBtn.style.cssText = "position:fixed;z-index:2147483647;display:none;"
      + "align-items:center;justify-content:center;gap:9px;width:56px;height:56px;"
      + "padding:0;overflow:hidden;background:linear-gradient(160deg,#2f8bff,#0b57d0);"
      + "color:#fff;border:2px solid rgba(255,255,255,0.9);border-radius:50%;cursor:pointer;"
      + "font:700 15px/1 sans-serif;direction:rtl;white-space:nowrap;"
      + "box-shadow:0 6px 18px rgba(0,0,0,0.45), inset 0 1px 0 rgba(255,255,255,0.35);"
      + "transition:width .18s ease, border-radius .18s ease;";
    const label = floatBtn.querySelector(".mini-idm-label");
    label.style.cssText = "opacity:0;transition:opacity .16s ease;";
    floatBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (currentVideo) openInApp(pageVideoUrl(currentVideo));
    });
    floatBtn.addEventListener("mouseenter", () => {
      clearTimeout(hideTimer);
      floatBtn.style.width = "212px";
      floatBtn.style.borderRadius = "28px";
      label.style.opacity = "1";
    });
    floatBtn.addEventListener("mouseleave", () => {
      floatBtn.style.width = "56px";
      floatBtn.style.borderRadius = "50%";
      label.style.opacity = "0";
      scheduleHide();
    });
    document.body.appendChild(floatBtn);
    return floatBtn;
  }

  function scheduleHide() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => { if (floatBtn) floatBtn.style.display = "none"; }, 400);
  }

  // مستطيل الفيديو لو ظاهر فعلًا على الشاشة، وإلا null
  function visibleRect(video) {
    if (!video || !video.isConnected) return null;
    const r = video.getBoundingClientRect();
    if (r.width < 120 || r.height < 60) return null; // فيديو صغير أو مخفي — سيبه
    if (r.bottom <= 0 || r.right <= 0) return null; // برّه الشاشة
    if (r.top >= window.innerHeight || r.left >= window.innerWidth) return null;
    const st = window.getComputedStyle(video);
    if (st.display === "none" || st.visibility === "hidden" || st.opacity === "0") return null;
    return r;
  }

  function showForVideo(video, r) {
    currentVideo = video;
    const btn = ensureFloatBtn();
    btn.style.top = Math.max(8, r.top + 8) + "px";
    btn.style.left = Math.max(8, r.left + 8) + "px";
    btn.style.display = "block";
    clearTimeout(hideTimer);
  }

  // فحص مكان الماوس: جوه مستطيل فيديو ظاهر = الزرار يظهر فوقه
  function checkPointer() {
    lastCheck = Date.now();
    if (!pointer.inWindow) return;
    let best = null;
    let bestRect = null;
    document.querySelectorAll("video").forEach((video) => {
      const r = visibleRect(video);
      if (!r) return;
      if (pointer.x < r.left || pointer.x > r.right) return;
      if (pointer.y < r.top || pointer.y > r.bottom) return;
      // لو أكتر من فيديو تحت الماوس، نختار الأكبر (المشغّل الأساسي)
      if (!bestRect || r.width * r.height > bestRect.width * bestRect.height) {
        best = video;
        bestRect = r;
      }
    });
    if (best) showForVideo(best, bestRect);
    else scheduleHide();
  }

  // الفحص بيتنادى بحد أقصى كل ١٠٠ مللي (throttle) عشان الصفحة تفضل سريعة
  function queueCheck() {
    if (checkTimer) return;
    const wait = Math.max(0, 100 - (Date.now() - lastCheck));
    checkTimer = setTimeout(() => { checkTimer = null; checkPointer(); }, wait);
  }

  document.addEventListener("mousemove", (e) => {
    pointer.x = e.clientX;
    pointer.y = e.clientY;
    pointer.inWindow = true;
    queueCheck();
  }, { capture: true, passive: true });

  // سكرول أو تغيير حجم: الفيديو بيتحرك تحت الماوس من غير ما يتحرك هو
  document.addEventListener("scroll", () => { if (pointer.inWindow) queueCheck(); },
    { capture: true, passive: true });
  window.addEventListener("resize", () => { if (pointer.inWindow) queueCheck(); }, { passive: true });
  document.addEventListener("mouseleave", () => { pointer.inWindow = false; scheduleHide(); });

  function watchFileLink(a) {
    if (a._miniIdmWatched || a._miniIdmOwn) return;
    a._miniIdmWatched = true;
    const btn = document.createElement("button");
    btn._miniIdmOwn = true;
    btn.textContent = "⬇";
    btn.title = "تحميل بـ Mini IDM";
    btn.style.cssText = "margin:0 5px;padding:3px 9px;font-size:15px;line-height:1.35;"
      + "cursor:pointer;background:#0b57d0;color:#fff;border:0;border-radius:6px;"
      + "vertical-align:middle;box-shadow:0 2px 6px rgba(0,0,0,0.25);";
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
    if (a._miniIdmWatched || a._miniIdmOwn) return;
    if (!a.getClientRects().length) return; // مخفي — سيبه
    a._miniIdmWatched = true;
    const btn = document.createElement("button");
    btn._miniIdmOwn = true;
    btn.textContent = "⬇";
    btn.title = "تحميل بـ Mini IDM";
    btn.style.cssText = "margin:0 5px;padding:3px 9px;font-size:15px;line-height:1.35;"
      + "cursor:pointer;background:#0b57d0;color:#fff;border:0;border-radius:6px;"
      + "vertical-align:middle;box-shadow:0 2px 6px rgba(0,0,0,0.25);";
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
    if (el._miniIdmWatched || el._miniIdmOwn) return;
    if (!el.getClientRects().length) return; // مخفي — سيبه
    el._miniIdmWatched = true;
    const btn = document.createElement("button");
    btn._miniIdmOwn = true;
    btn.textContent = "⬇";
    btn.title = "تحميل بـ Mini IDM";
    btn.style.cssText = "margin:0 5px;padding:3px 9px;font-size:15px;line-height:1.35;"
      + "cursor:pointer;background:#0b57d0;color:#fff;border:0;border-radius:6px;"
      + "vertical-align:middle;box-shadow:0 2px 6px rgba(0,0,0,0.25);";
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      openInApp(location.href);
    });
    el.after(btn);
  }

  function scan() {
    document.querySelectorAll("a[href]").forEach((a) => {
      if (isFileLink(a.href)) watchFileLink(a);
      // يوتيوب: بنكتفي بزرار الفيديو. قوايم يوتيوب فيها عناصر مكتوب عليها
      // "Download"، ولو حطينا ⬇ جنبها هتبقى زحمة ومش مفيدة
      else if (!isYouTubeHost() && (isDownloadText(a.textContent) || isDownloadText(a.href)
               || isDownloadText(a.title))) watchDownloadLink(a);
    });
    if (isYouTubeHost()) return;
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
