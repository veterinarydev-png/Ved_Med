# Vet med 0.4.12 — One-click Windows desktop build

على Windows 10/11 بنظام 64-bit، فك ضغط الحزمة. أسهل طريقة هي الضغط مرتين على `START_VET_MED_BUILD.cmd`، أو افتح PowerShell داخل مجلد `Vet_med` وشغّل:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\BUILD_VET_MED_ONE_CLICK.ps1 -ApiBaseUrl https://vetmed.local:8765
```

السكربت يقوم بالآتي بالترتيب:

1. يتحقق من Windows x64 ووجود `winget`.
2. يثبت Node.js 22.x عند الحاجة، وRust stable، وأدوات Microsoft C++ Build Tools اللازمة لـMSVC.
3. يجهّز بيئة Visual Studio للمترجم `cl.exe` ويختار Rust target `x86_64-pc-windows-msvc`.
4. يتحقق من WebView2 Runtime ويثبت Microsoft Evergreen Runtime عند غيابه (يتطلب اتصالاً بخوادم Microsoft).
5. يثبت تبعيات React/Vite، ثم يشغّل TypeScript type-check وVite production build.
6. يبني Tauri NSIS `.exe` ويكتب `Vet-med-release-manifest.txt` وبصمة SHA-256.

الناتج:
`apps\desktop\src-tauri\target\release\bundle\nsis\`

## إعداد عنوان الخادم

العنوان الافتراضي هو `https://vetmed.local:8765`. يجب أن يشير DNS أو ملف hosts إلى IP جهاز الخادم، وأن يكون الشهادة صالحة لهذا الاسم. يمكن تمرير عنوان آخر إلى السكربت، وسيُسمح للأصل نفسه في CSP الخاصة بالنسخة المبنية:

```powershell
.\BUILD_VET_MED_ONE_CLICK.ps1 -ApiBaseUrl https://192.168.1.10:8765
```

لكن يجب عند استخدام IP أن يحتوي SAN في شهادة الخادم على هذا الـIP، وأن تثبّت شهادة CA على كل جهاز عميل. لا تستخدم HTTP على شبكة العيادة.

يمكن استخدام npm mirror معتمد:

```powershell
.\BUILD_VET_MED_ONE_CLICK.ps1 -Registry https://<approved-npm-mirror>/
```

## ما الذي لا يفعله السكربت؟

هذا السكربت يبني **برنامج سطح المكتب للعميل** فقط. لا يثبت قاعدة PostgreSQL ولا يجهز API على جهاز الخادم ولا ينشئ حساب المدير أو شهادات العيادة. هذه خطوات نشر منفصلة موثقة في `README.md` و`docs/USER_GUIDE_AR.md`؛ لا تعتبر العيادة جاهزة للاستخدام حتى تنجح اختبارات PostgreSQL وLAN/TLS والصلاحيات والنسخ الاحتياطي والاستعادة.

## GitHub Actions

الملف `.github/workflows/windows-release.yml` يشغّل 53 اختبار API، ويفحص Python والمهاجرات، ثم يبني NSIS على Windows runner ويرفع EXE وملف SHA-256 كـArtifact. وجود الملف داخل المصدر لا يعني أن workflow نُفّذ؛ تأكد من نجاح تشغيله في تبويب Actions بعد رفع المصدر إلى GitHub.
