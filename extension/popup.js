// Mini IDM — popup: الحالة، تحميل الصفحة، وإضافة الزرار للصفحة
const API = "http://127.0.0.1:8765";
const statusEl = document.getElementById("status");
const resultEl = document.getElementById("result");

async function apiFetch(path) {
  // توكن الربط (3.0): بيتولد مرة واحدة ويتخزن، والبرنامج بيقبله أول مرة
  const token = await miniidmToken();
  return fetch(API + path, { headers: { "X-MiniIDM-Token": token } });
}

function setStatus(text, color) {
  statusEl.textContent = text;
  statusEl.style.color = color;
}

async function refresh() {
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
      setStatus("متصل بالبرنامج ✅", "#188038");
      try { await chrome.action.setBadgeText({ text: "" }); } catch (e) {}
    } else if (res.status === 401) {
      // توكن مش مطابق: البرنامج شغال بس مربوط بحاجة تانية
      setStatus("الربط محتاج إعادة ضبط — من البرنامج: الملف ← إعادة ضبط الربط",
                "#e37400");
    } else {
      setStatus("البرنامج شغال بس مش قادر أوصل له — جرّب تقفله وتفتحه تاني", "#e37400");
    }
  } catch (e) {
    setStatus("البرنامج شغال بس مش قادر أتأكد من الربط", "#e37400");
  }
}

document.getElementById("dl").addEventListener("click", async () => {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0];
  if (!tab || !tab.url || !tab.url.startsWith("http")) {
    resultEl.textContent = "الصفحة دي ملهاش رابط ينفع يتحمل";
    return;
  }
  try {
    const res = await apiFetch("/open?url=" + encodeURIComponent(tab.url));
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
