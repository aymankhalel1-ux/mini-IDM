# سياسة الخصوصية — Mini IDM

آخر تحديث: 21 ديسمبر 2026

## بالعربي

إضافة المتصفح **Mini IDM** وبرنامج **Mini IDM** على جهازك بيشتغلوا مع بعض على نفس الجهاز، ومفيش أي بيانات بتتبعت لمطوّر البرنامج ولا لأي طرف تالت.

- **اللي بيتبعت:** الإضافة بتبعت للبرنامج اللي على جهازك عنوان الصفحة أو رابط الفيديو/الملف اللي انت اخترت تحمّله، ومعاه Referer وUser-Agent عشان المواقع اللي بترفض الطلبات من غيرهم تشتغل.
- **فين بيروح:** على `127.0.0.1` — يعني البرنامج اللي على جهازك بس. مفيش سيرفر خارجي، ومفيش analytics.
- **اللي بيتحفظ:** إعدادات بسيطة (مكان الزرار، مقاس النافذة، اللغة، عدد الاتصالات، حد السرعة). مفيش سجل تصفّح ولا روابط ولا كوكيز بتتحفظ عندنا.
- **الكوكيز:** لما تنزّل فيديو من موقع محتاج تسجيل دخول، البرنامج بيقرا كوكيز المتصفح **محليًا** (عن طريق yt-dlp) ويبعت الطلب للموقع نفسه. مفيش كوكي بيتبعت لأي طرف تالت، ومفيش كوكيز بتتحفظ عندنا.
- **مفيش بيع ولا مشاركة** لأي بيانات مع أي جهة.
- **الحذف:** اقفل الإضافة أو احذفها من المتصفح، وامسح ملف `~/.miniidm_state.json` لو عايز تشيل الإعدادات.

## English

The Mini IDM browser extension and the Mini IDM desktop app work together on your own machine. No data is sent to the developer or to any third party.

- **What is sent:** the extension sends the page or media/file URL you chose to download, plus the Referer and User-Agent headers, to the app running on your computer.
- **Where it goes:** `127.0.0.1` only — the local app. No external servers, no analytics.
- **What is stored:** simple settings (button position, window size, language, connection count, speed limit). No browsing history, no URL log, no cookies are stored by us.
- **Cookies:** when you download a video from a site that requires a login, the app reads your browser cookies **locally** (through yt-dlp) and sends the request to that site itself. No cookie is shared with any third party, and no cookies are stored by us.
- **No sale or sharing** of any data.
- **Deletion:** remove the extension from the browser, and delete `~/.miniidm_state.json` to clear settings.

Contact: the repository issues page — https://github.com/aymankhalel1-ux/mini-IDM/issues
