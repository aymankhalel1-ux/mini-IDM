# Mini IDM: مدير تحميل بسيط وسريع

برنامج تحميل للفيديوهات والملفات المباشرة، بواجهة عربية، ومعاه إضافة متصفح تعترض التحميلات زي برامج التحميل المعروفة. الإصدار الحالي: **3.13.0**.

## المميزات

- اختيار الجودة قبل التحميل: البرنامج بيجيب الجودات المتاحة وحجمها التقريبي، والتحميل ما يبدأش غير لما تدوس «بدء التحميل».
- تحميل على أجزاء متوازية (عدد الأجزاء 4 أو 8 أو 16 أو 32، الافتراضي 8)، مع استئناف من مكان ما وقف.
- تصنيف تلقائي في مجلدات حسب نوع الملف: فيديو / صوت / مضغوط / برامج / مستندات / صور.
- مراقبة الحافظة: أول ما تنسخ رابط تحميل بيتحط في خانة الرابط لوحده.
- أيقونة جنب الساعة: قفل النافذة بيخلي البرنامج شغال في الخلفية.
- حد أقصى للسرعة من قائمة «الملف».
- فيديو واحد من قائمة التشغيل: لو فتحت فيديو من قائمة، بينزل الفيديو اللي اخترته لوحده مش القائمة كلها.
- حساب ويندوز مستقل: كل مستخدم ويندوز على نفس الجهاز ليه نسخته الشغالة، فالحسابين ما بيتعاركوش على نفس البرنامج.
- مواقع فيديو كتير بفضل yt-dlp، ودمج الصوت والصورة بـ ffmpeg.
- إضافة متصفح لكروم وإيدج: الإضافة بتكلم البرنامج على 127.0.0.1 وبتفتحه والرابط جاهز.
- بيحفظ الإعدادات وقائمة التحميلات في `~/.miniidm_state.json` ويرجعها زي ما كانت.

## التشغيل من المصدر

1. ثبّت Python 3.
2. `pip install requests yt-dlp`
3. ثبّت ffmpeg، أو سيبه: البرنامج بيحاول ينزّله ويفكّه لوحده أول مرة.
4. شغّل: `python downloader.py`

## بناء الملف التنفيذي

- ويندوز: شغّل `build.bat`، وبعد ما يخلص هتلاقي `dist\MiniIDM.exe`.
- لينكس: شغّل `bash build.sh`، وهتلاقي `dist/MiniIDM`.
- ملف التثبيت: افتح `installer.iss` في Inno Setup 6 واضغط Compile، هيطلع `installer\MiniIDM-Setup.exe`.

## إضافة المتصفح

مجلد الإضافة اسمه `extension` وبيبقى جنب `downloader.py` (أو جنب الـ exe بعد التثبيت). من البرنامج: قائمة «الملف» ← «فتح مجلد إضافة المتصفح (كروم/إيدج)». وبعدين في كروم أو إيدج: `chrome://extensions` ← فعّل Developer mode ← Load unpacked ← اختار مجلد `extension`.

## ربط الإضافة وصلاحياتها

- **مفيش كود ربط.** الإضافة بتتكلم مع البرنامج على `127.0.0.1` مباشرة: أول ما البرنامج يشتغل، أي صفحة تدوس فيها الزرار تتحوّل للبرنامج على طول. (كود الربط اتشال في 3.11.5.)
- **صلاحيات الإضافة:** الإضافة بتطلب أقل صلاحيات ممكنة: الوصول لبرنامج Mini IDM على `127.0.0.1` بس، والصفحة الحالية لما تدوس الزرار. مش بتقرا باقي المواقع في الخلفية.
- **المواقع اللي بتحمي نفسها:** لو الموقع رجّع 403 أو صفحة فحص زي Cloudflare، البرنامج بيقول اسم الموقع والسبب، وبينصحك تفتح اللينك في المتصفح وتدوس زرار الإضافة — كده الطلب بيخرج من المتصفح ومعاه الكوكيز.
- المشروع كله مرخّص تحت رخصة MIT (شوف ملف `LICENSE`).

## ملفات المشروع

| الملف | وظيفته |
| --- | --- |
| `downloader.py` | البرنامج نفسه |
| `build.bat` | بناء exe لويندوز |
| `build.sh` | بناء ملف تنفيذي للينكس |
| `downloader.spec` | إعداد PyInstaller |
| `installer.iss` | سكربت Inno Setup لملف التثبيت |

## English (short)

Mini IDM is a download manager with an Arabic interface: a quality picker before downloading, parallel segmented downloads with resume, automatic category folders, clipboard link capture, a tray icon, a speed limit, single video from a playlist, one running instance per Windows account, and a browser extension that talks to the app on 127.0.0.1.

The app script is `downloader.py`. Run it with `python downloader.py` (needs `requests`, `yt-dlp` and ffmpeg), or build the exe with `build.bat` on Windows (`build.sh` on Linux). The installer is built from `installer.iss` with Inno Setup 6. The browser extension lives in the `extension` folder next to the program and is not included in this repository.
