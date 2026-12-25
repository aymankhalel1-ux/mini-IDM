// Mini IDM — توكن الربط مع البرنامج (3.0)
// الإضافة بتولّد توكن عشوائي مرة واحدة، بتخزنه في chrome.storage، وبتبعتُه
// مع كل طلب في هيدر X-MiniIDM-Token. البرنامج بيقبل أول توكن يشوفه ويحفظه،
// وبعد كده بيرفض أي توكن تاني — فأي إضافة أو سكربت تاني على الجهاز ما يقدرش
// يتحكم في البرنامج. لو احتجت تربط من جديد: قائمة الملف في البرنامج ←
// «إعادة ضبط الربط».
const MINIIDM_TOKEN_KEY = "apiToken";

async function miniidmToken() {
  try {
    const got = await chrome.storage.local.get([MINIIDM_TOKEN_KEY]);
    if (got && got[MINIIDM_TOKEN_KEY]) return got[MINIIDM_TOKEN_KEY];
  } catch (e) { /* التخزين مش متاح — بنولّد توكن للجلسة دي */ }
  const bytes = new Uint8Array(24);
  crypto.getRandomValues(bytes);
  const token = Array.from(bytes).map((b) => b.toString(16).padStart(2, "0")).join("");
  try {
    await chrome.storage.local.set({ [MINIIDM_TOKEN_KEY]: token });
  } catch (e) { /* مش مشكلة: هيتبعت ويتربط في أول طلب */ }
  return token;
}
