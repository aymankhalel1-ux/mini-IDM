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

  // حجم الزرار (أصغر من الأول) والهامش عن حواف الشاشة
  const BTN_SIZE = 46;
  const BTN_MARGIN = 8;
  // إزاحة الزرار عن مكانه الافتراضي (فوق الفيديو) — المستخدم بيسحبه في مكانه
  let dragOffset = { dx: 0, dy: 0 };
  // لما يكون الزرار في إيد المستخدم (pointerdown) بنوقف متابعة الماوس،
  // وإلا showForVideo بترجّعه لمكانه الافتراضي مع كل حركة ماوس — ده اللي
  // كان مخلي الزرار "مايتحركش" وهو فعلاً بيتسحب.
  let draggingActive = false;

  function _storage() {
    try {
      if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
        return chrome.storage.local;
      }
    } catch (e) {}
    return null;
  }

  function loadDragOffset() {
    const st = _storage();
    if (!st) return;
    try {
      st.get(["floatOffset"], (v) => {
        const o = v && v.floatOffset;
        if (o && typeof o.dx === "number" && typeof o.dy === "number") {
          dragOffset = { dx: o.dx, dy: o.dy };
        }
      });
    } catch (e) {}
  }

  function saveDragOffset() {
    const st = _storage();
    if (!st) return;
    try { st.set({ floatOffset: dragOffset }); } catch (e) {}
  }

  function clampToScreen(v, max) {
    return Math.min(Math.max(BTN_MARGIN, v), Math.max(BTN_MARGIN, max));
  }

  function ensureFloatBtn() {
    if (floatBtn) return floatBtn;
    floatBtn = document.createElement("button");
    floatBtn._miniIdmOwn = true;   // زرارنا إحنا — الفحص بيتخطاه
    floatBtn.setAttribute("aria-label", "تحميل بـ Mini IDM");
    floatBtn.innerHTML =
      '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">'
      + '<path d="M12 3v11" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/>'
      + '<path d="M7 10.4 L12 15.4 L17 10.4" stroke="#fff" stroke-width="2.6"'
      + ' stroke-linecap="round" stroke-linejoin="round"/>'
      + '<path d="M5 20h14" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/>'
      + '</svg><span class="mini-idm-label">تحميل بـ Mini IDM</span>';
    // دايرة واضحة وهي واقفة، وبتتوسّع لكبسولة بالكلام لما الماوس يقرب منها.
    // ممكن تتسحب بالماوس أو بالإصبع، ومكانها بيتحفظ.
    floatBtn.style.cssText = "position:fixed;z-index:2147483647;display:none;"
      + "align-items:center;justify-content:center;gap:8px;width:" + BTN_SIZE + "px;"
      + "height:" + BTN_SIZE + "px;"
      + "padding:0;overflow:hidden;background:linear-gradient(160deg,#2f8bff,#0b57d0);"
      + "color:#fff;border:2px solid rgba(255,255,255,0.9);border-radius:50%;cursor:pointer;"
      + "font:700 14px/1 sans-serif;direction:rtl;white-space:nowrap;touch-action:none;"
      + "user-select:none;-webkit-user-select:none;"
      + "box-shadow:0 5px 15px rgba(0,0,0,0.42), inset 0 1px 0 rgba(255,255,255,0.35);"
      + "transition:width .18s ease, border-radius .18s ease;";
    const label = floatBtn.querySelector(".mini-idm-label");
    label.style.cssText = "opacity:0;transition:opacity .16s ease;";

    let dragging = false, dragMoved = false, dragStart = null, swallowClick = false;

    floatBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (swallowClick) { swallowClick = false; e.preventDefault(); return; }
      if (currentVideo) openInApp(pageVideoUrl(currentVideo));
    });
    floatBtn.addEventListener("mouseenter", () => {
      if (dragging) return;
      clearTimeout(hideTimer);
      floatBtn.style.width = "196px";
      floatBtn.style.borderRadius = "23px";
      label.style.opacity = "1";
    });
    floatBtn.addEventListener("mouseleave", () => {
      if (dragging) return;
      floatBtn.style.width = BTN_SIZE + "px";
      floatBtn.style.borderRadius = "50%";
      label.style.opacity = "0";
      scheduleHide();
    });

    // سحب الزرار: بنفرّق بين الضغطة العادية (تحميل) والسحب (تغيير المكان)
    floatBtn.addEventListener("pointerdown", (e) => {
      if (e.button !== undefined && e.button !== 0) return;
      clearTimeout(hideTimer);
      dragging = true;
      draggingActive = true;
      dragMoved = false;
      const r = floatBtn.getBoundingClientRect();
      dragStart = { x: e.clientX, y: e.clientY, top: r.top, left: r.left };
      try { floatBtn.setPointerCapture(e.pointerId); } catch (err) {}
    });

    floatBtn.addEventListener("pointermove", (e) => {
      if (!dragging || !dragStart) return;
      const dx = e.clientX - dragStart.x;
      const dy = e.clientY - dragStart.y;
      if (!dragMoved && Math.abs(dx) + Math.abs(dy) < 5) return;
      dragMoved = true;
      const left = clampToScreen(dragStart.left + dx, window.innerWidth - BTN_SIZE - BTN_MARGIN);
      const top = clampToScreen(dragStart.top + dy, window.innerHeight - BTN_SIZE - BTN_MARGIN);
      floatBtn.style.left = left + "px";
      floatBtn.style.top = top + "px";
      e.preventDefault();
    });

    const endDrag = (e) => {
      if (!dragging) return;
      dragging = false;
      draggingActive = false;
      if (dragMoved) {
        swallowClick = true;
        setTimeout(() => { swallowClick = false; }, 500);
        const r = floatBtn.getBoundingClientRect();
        const vid = currentVideo ? visibleRect(currentVideo) : null;
        if (vid) {
          // بنحفظ الإزاحة عن المكان الافتراضي (فوق الفيديو) مش مكان مطلق،
          // عشان الزرار يفضل مع الفيديو مهما اتحرك أو اتكبّر
          dragOffset = {
            dx: Math.round(r.left - Math.max(BTN_MARGIN, vid.left + BTN_MARGIN)),
            dy: Math.round(r.top - Math.max(BTN_MARGIN, vid.top + BTN_MARGIN))
          };
          saveDragOffset();
        }
        try { floatBtn.releasePointerCapture(e.pointerId); } catch (err) {}
      }
      dragStart = null;
      // بعد ما نسيب الزرار نرجّعه يظهر في مكانه الجديد على طول (بدل ما نستنى
      // حركة ماوس تانية، اللي مش بتحصل لو المستخدم سابه في ركن بعيد عن الفيديو)
      const vr = currentVideo ? visibleRect(currentVideo) : null;
      if (vr) showForVideo(currentVideo, vr);
      else scheduleHide();
    };
    floatBtn.addEventListener("pointerup", endDrag);
    floatBtn.addEventListener("pointercancel", endDrag);

    document.body.appendChild(floatBtn);
    loadDragOffset();
    return floatBtn;
  }

  function scheduleHide() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      if (floatBtn && !draggingActive) floatBtn.style.display = "none";
    }, 400);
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
    if (draggingActive) return;   // الزرار في إيد المستخدم — مش وقته
    const btn = ensureFloatBtn();
    // المكان الافتراضي فوق الفيديو + الإزاحة اللي المستخدم سحبها
    const left = clampToScreen(Math.max(BTN_MARGIN, r.left + BTN_MARGIN) + dragOffset.dx,
                               window.innerWidth - BTN_SIZE - BTN_MARGIN);
    const top = clampToScreen(Math.max(BTN_MARGIN, r.top + BTN_MARGIN) + dragOffset.dy,
                              window.innerHeight - BTN_SIZE - BTN_MARGIN);
    btn.style.left = left + "px";
    btn.style.top = top + "px";
    btn.style.display = "block";
    clearTimeout(hideTimer);
  }

  // فحص مكان الماوس: جوه مستطيل فيديو ظاهر = الزرار يظهر فوقه
  function checkPointer() {
    lastCheck = Date.now();
    if (draggingActive) return;   // بنسحب الزرار دلوقتي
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
    else if (dragOffset.dx || dragOffset.dy) {
      // المستخدم ظبّط مكان الزرار بنفسه، فمش منطقي يختفي كل ما الماوس يبعد
      // عن الفيديو — نخفيه بس لو مفيش فيديو ظاهر خلاص.
      if (!currentVideo || !visibleRect(currentVideo)) scheduleHide();
    } else {
      scheduleHide();
    }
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
