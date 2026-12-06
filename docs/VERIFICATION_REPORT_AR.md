# تقرير التحقق الهندسي — Vet med

**تاريخ التحقق:** 4 ديسمبر 2026  
**المستودع:** `mahmoudfarhatwork-hub/Ved_Med`  
**فرع العمل:** `work/sync-control-ui-2026-12-01`  
**رأس الكود الذي اجتاز الاختبارات:** `cf5086e9d4e5f0a6f63f36c54b5fa9d0ee9a5b05`  
**PR:** [#4 — Draft، لم يُدمج](https://github.com/mahmoudfarhatwork-hub/Ved_Med/pull/4)  

## نتيجة الاختبارات المثبتة

- [Windows workflow #105](https://github.com/mahmoudfarhatwork-hub/Ved_Med/actions/runs/47347728699): **6/6 وظائف ناجحة** على الرأس أعلاه.
- [LAN sandbox #17](https://github.com/mahmoudfarhatwork-hub/Ved_Med/actions/runs/47347728678): **1/1 وظيفة ناجحة**. أنشأ الاختبار ثلاث عقد FastAPI وثلاث قواعد PostgreSQL 17 مستقلة، واختبر الاقتران والانقطاع والعودة والتأكيد ومنع تكرار الحدث.
- اختبارات Backend: **233 ناجحة**، و48 تحذيرًا، خلال 59.25 ثانية.
- PostgreSQL 17: الترحيلات وقيود السجلات المالية/المخزنية واختبارات التزامن والنسخ المشفر والاستعادة نجحت.
- Windows NSIS: بناء المثبت، تثبيت/تشغيل/إزالة، فحص بقاء بيانات ProgramData، وفحص صلاحيات LocalService وملف CA الخاص نجحت داخل Windows runner.
- نسخة الاختبار التي أنتجها ذلك التشغيل: [Draft Release](https://github.com/mahmoudfarhatwork-hub/Ved_Med/releases/tag/untagged-3308fbad2b8384158eaf)، ملف `Vet.med_0.4.21_x64-setup.exe` مع ملف SHA-256 manifest. هذا إصدار تجريبي غير موقّع رقميًا، وليس إصدار إنتاج.

## حدود ما تم اختباره

1. اختبار Windows installer يتعمّد ضبط `VETMED_SKIP_SERVER_SETUP=1`؛ لذلك **لم** يختبر إعداد الخادم لأول مرة أو تثبيت PostgreSQL بواسطة Winget.
2. LAN sandbox اختبار حقيقي داخل GitHub-hosted Linux runners وDocker، لكنه ليس أجهزة Windows فعلية على شبكة عيادة.
3. لا يوجد مشروع Android في المستودع؛ التطبيق الحالي Tauri Desktop ومُهيّأ لإنتاج NSIS/Windows. إضافة اختبار Android الآن ستكون اختبارًا لمنتج غير موجود.
4. لا يوجد جهاز Desktop Commander متصل لتنفيذ اختبار يدوي على كمبيوتر المستخدم أو أجهزة العيادة.
5. لا يوجد إثبات نشر Cloud API أو اختبار End-to-End فعلي مع Supabase، ولا اختبار استعادة Cloud على Staging.
6. عامل نقل المزامنة الدوري وRetry/Backoff موجودان ويختبران آليًا، لكن الأحداث الواردة ما زالت `staged_not_applied`. لا يوجد محرك تطبيق للمزامنة الواردة أو واجهة تعارضات مكتملة أو مزامنة مرفقات أو Failover/Cutover آمن.

## تقدير الإنجاز

تقدير هندسي تقريبي للنسخة النهائية Local + Cloud + Hybrid + Failover: **48%**. هذا تقدير حالة المنتج وليس نسبة عدد الملفات أو الاختبارات الناجحة.

- P0 — خط الأساس والـCI: 100%
- P1 — بيانات/عمليات/صلاحيات: 70%
- P2 — النسخ المحلي والاستعادة: 65%
- P3 — Local Windows/LAN: 50%
- P4 — Cloud/Supabase: 35%
- P5 — Hybrid sync/apply/conflicts: 25%
- P6 — Failover/Cutover/Rollback: 0%
- P7 — الواجهة والتقارير والطباعة: 55%
- P8 — قبول العيادة والإصدار: 0%

## النواقص التي تمنع الاعتماد التجاري

- تشغيل واختبار first-run server setup على Windows نظيف، وإعادة تشغيل Windows والتحقق من عودة PostgreSQL/API تلقائيًا.
- اختبار عميلين Windows فعليين على LAN، TLS، انقطاع الشبكة، وعودة الاتصال.
- اختبار النسخ والاستعادة على وسيط منفصل وبيئة Staging معزولة.
- نشر Cloud API على استضافة معتمدة من صاحب الحساب، واختبار Login/CRUD/Storage/Backup/Restore فعليًا.
- تطوير Inbox apply engine، mapping للعلاقات، idempotency عند التطبيق، إدارة تعارضات المدير، ومزامنة المرفقات.
- تنفيذ منع split-brain واختبار التحويل والعودة وRollback.
- مراجعة التقارير والطباعة والصلاحيات من الطبيب والاستقبال والمدير، ثم توقيع قبول العيادة.

**الحكم الحالي:** نسخة اختبار Windows ناجحة آليًا، لكنها ليست مثبتة القبول الميداني أو جاهزة للاستخدام التجاري. لم يتم دمج PR #4 ولم يتغير `main`.
