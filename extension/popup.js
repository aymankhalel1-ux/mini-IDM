// Mini IDM — popup: الحالة، كود الربط، تحميل الصفحة، وإضافة الزرار للصفحة
const API = "http://127.0.0.1:8765";
const statusEl = document.getElementById("status");
const resultEl = document.getElementById("result");
const tokenEl = document.getElementById("token");

async function getToken() {
  try {
    const got = await chrome.storage.local.get("apiToken");
    return got.apiToken || "";
  } catch (e) { return ""; }
}

async function apiFetch(path) {
  const token = await getToken();
  return fetch(API + path, { headers: { "X-MiniIDM-Token": token } });
}

function setStatus(text, color) {
  statusEl.textContent = text;
  statusEl.style.color = color;
}

async function refresh() {
  tokenEl.value = await getToken();
  let alive = false;
  try {
    const res = await fetch(API + "/ping");
    const data = await res.json();
    alive = !!data.ok;
  } catch (e) { alive = false; }

  if (!alive) {
    setStatus("البرنامج مش شغال — افتح Mini IDM الأول", "#c0392b");
    return;
  }
  try {
    const res = await apiFetch("/check");
    if (res.ok) {
      setStatus("متصل ومربوط ✅", "#188038");
      try { await chrome.action.setBadgeText({ text: "" }); } catch (e) {}
    } else {
      setStatus("البرنامج شغال بس الإضافة مش مربوطة — اكتب الكود تحت", "#e37400");
    }
  } catch (e) {
    setStatus("البرنامج شغال بس مش قادر أتأكد من الربط", "#e37400");
  }
}

document.getElementById("save").addEventListener("click", async () => {
  const value = (tokenEl.value || "").trim().toUpperCase();
  if (!value) { resultEl.textContent = "اكتب الكود الأول"; return; }
  await chrome.storage.local.set({ apiToken: value });
  try {
    const res = await apiFetch("/check");
    if (res.ok) {
      resultEl.textContent = "تم الربط ✅";
      try { await chrome.action.setBadgeText({ text: "" }); } catch (e) {}
      await refresh();
    } else {
      resultEl.textContent = "الكود مش صح — هاته من البرنامج: الملف > كود ربط الإضافة";
    }
  } catch (e) {
    resultEl.textContent = "البرنامج مش شغال";
  }
});

document.getElementById("dl").addEventListener("click", async () => {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0];
  if (!tab || !tab.url || !tab.url.startsWith("http")) {
    resultEl.textContent = "الصفحة دي ملهاش رابط ينفع يتحمل";
    return;
  }
  try {
    const res = await apiFetch("/open?url=" + encodeURIComponent(tab.url));
    if (res.status === 401) {
      resultEl.textContent = "الإضافة مش مربوطة — اكتب كود الربط تحت";
      return;
    }
    const data = await res.json();
    resultEl.textContent = data.message || (data.ok ? "تم الإرسال إلى البرنامج ✅" : "تعذر الإرسال");
  } catch (e) {
    resultEl.textContent = "افتح برنامج Mini IDM الأول، وبعدين جرّب تاني";
  }
});

document.getElementById("inject").addEventListener("click", async () => {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0];
  if (!tab || !tab.id || !tab.url || !tab.url.startsWith("http")) {
    resultEl.textContent = "الصفحة دي مش صفحة ويب عادية";
    return;
  }
  try {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
    resultEl.textContent = "الزرار اتضاف في الصفحة دي ✅";
  } catch (e) {
    resultEl.textContent = "مش قادر أضيف الزرار في الصفحة دي";
  }
});

// ── زرار يوتيوب التلقائي (2.1) ──────────────────────────────────────
// صلاحية يوتيوب اختيارية: بنطلبها هنا بس لما المستخدم يدوس الزرار (لازم
// ضغطة منه). بعد ما تتوافق، الـ background بيسجّل content script ليوتيوب
// فبيظهر الزرار لوحده على كل فيديو من غير أي خطوة تانية.
const YT_ORIGINS = ["https://*.youtube.com/*"];
const ytBtn = document.getElementById("yt");
const ytState = document.getElementById("ytstate");

async function youTubeGranted() {
  try { return await chrome.permissions.contains({ origins: YT_ORIGINS }); }
  catch (e) { return false; }
}

function paintYouTube(granted) {
  ytBtn.textContent = granted ? "إيقاف الزرار التلقائي" : "شغّل الزرار التلقائي على يوتيوب";
  ytBtn.style.background = granted ? "#f1f3f4" : "#1a73e8";
  ytBtn.style.color = granted ? "#202124" : "#fff";
  ytBtn.style.border = granted ? "1px solid #dadce0" : "0";
}

async function refreshYouTube() {
  const granted = await youTubeGranted();
  paintYouTube(granted);
  ytState.textContent = granted
    ? "شغّال ✅ — الزرار بيظهر لوحده على كل فيديو يوتيوب من غير أي خطوة."
    : "تشغيله بيطلب صلاحية يوتيوب مرة واحدة بس، وبعدها الزرار بيظهر لوحده على كل فيديو.";
}

function isYouTubeUrl(url) {
  return /^https:\/\/([^/]+\.)?youtube\.com\//.test(url || "");
}

ytBtn.addEventListener("click", async () => {
  const granted = await youTubeGranted();
  try {
    if (granted) {
      await chrome.permissions.remove({ origins: YT_ORIGINS });
      ytState.textContent = "اتوقف — الزرار مش هيظهر لوحده على يوتيوب.";
    } else {
      const ok = await chrome.permissions.request({ origins: YT_ORIGINS });
      if (!ok) {
        ytState.textContent = "ما اتوافقش على الصلاحية — الزرار مش هيظهر لوحده.";
      } else {
        ytState.textContent = "اتشغّل ✅ — الزرار هيظهر لوحده على كل فيديو يوتيوب.";
        // الصفحة المفتوحة دلوقتي: نحقن الزرار فيها فورًا من غير ريفريش
        try {
          const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
          const tab = tabs && tabs[0];
          if (tab && tab.id && isYouTubeUrl(tab.url)) {
            await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
          }
        } catch (e) {}
      }
    }
  } catch (e) {
    ytState.textContent = "مش قادر أغيّر الصلاحية — جرّب من صفحة الإضافات.";
  }
  paintYouTube(await youTubeGranted());
});

refreshYouTube();
refresh();
