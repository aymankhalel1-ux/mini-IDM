// Mini IDM — popup: حالة الاتصال بالبرنامج + تحميل الصفحة الحالية
const API = "http://127.0.0.1:8765";
const statusEl = document.getElementById("status");
const resultEl = document.getElementById("result");

async function ping() {
  try {
    const res = await fetch(API + "/ping");
    const data = await res.json();
    if (data.ok) {
      statusEl.textContent = "متصل ✅ — البرنامج شغال";
      statusEl.style.color = "green";
      return true;
    }
    statusEl.textContent = "مش متصل";
    statusEl.style.color = "red";
    return false;
  } catch (e) {
    statusEl.textContent = "مش متصل — افتح برنامج Mini IDM الأول";
    statusEl.style.color = "red";
    return false;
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
    const res = await fetch(API + "/open?url=" + encodeURIComponent(tab.url));
    const data = await res.json();
    resultEl.textContent = data.message || (data.ok ? "تم الإرسال إلى البرنامج ✅" : "تعذر الإرسال");
  } catch (e) {
    resultEl.textContent = "افتح برنامج Mini IDM الأول، وبعدين جرّب تاني";
  }
});

ping();
