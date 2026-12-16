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

refresh();
