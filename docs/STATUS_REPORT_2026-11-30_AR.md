# تقرير حالة Vet med — 30 نوفمبر 2026

## 1. الملخص التنفيذي

- المستودع المستخدم هو الحساب الاحتياطي: `mahmoudfarhatwork-hub/Ved_Med`.
- فرع العمل: `work/cloud-readiness-2026-11-30`.
- PR #2 مفتوح كـ Draft ولم يُدمج.
- آخر commit تم التحقق منه: `f840b85e9b527f372d1967acc27d184701a40c64`.
- CI رقم [46437886662](https://github.com/mahmoudfarhatwork-hub/Ved_Med/actions/runs/46437886662) نجح: **6/6**.
- Backend: **129 اختبارًا ناجحًا**.
- نسخة Windows 0.4.21 التجريبية منشورة كـ Draft Release.

## 2. تفاصيل CI

| البوابة | النتيجة |
|---|---|
| Desktop frontend typecheck + build | ناجحة |
| Backend tests + SQLite migration smoke | ناجحة — 129 اختبارًا |
| PostgreSQL 17 migrations + append-only | ناجحة |
| PostgreSQL 17 concurrency / FEFO / finance | ناجحة |
| PostgreSQL 17 encrypted backup + restore | ناجحة |
| Windows NSIS build + install/launch/uninstall | ناجحة |

- [تشغيل CI](https://github.com/mahmoudfarhatwork-hub/Ved_Med/actions/runs/46437886662)
- [Draft Release](https://github.com/mahmoudfarhatwork-hub/Ved_Med/releases/tag/untagged-2d1b9e244f686130e00b)
- المثبت: `Vet.med_0.4.21_x64-setup.exe` — 2,056,375 bytes.
- SHA-256: `7875db174ebbdf387f61d053c8721b352c2469f63e8e93df4685d6a0e2337ee0`.
- [تحميل المثبت](https://github.com/mahmoudfarhatwork-hub/Ved_Med/releases/download/untagged-2d1b9e244f686130e00b/Vet.med_0.4.21_x64-setup.exe)
- [تحميل manifest](https://github.com/mahmoudfarhatwork-hub/Ved_Med/releases/download/untagged-2d1b9e244f686130e00b/Vet-med-release-manifest.txt)

هذه نسخة اختبار Draft، وليست إصدار Production. ملف EXE هو Desktop client، ولا يحتوي FastAPI أو PostgreSQL server.

## 3. ما تم إنجازه

- سجلات طبية للمالكين والحيوانات والزيارات والتشخيصات والوصفات والتطعيمات والفحوصات والإجراءات والتخدير والتنويم والمتابعات والمرفقات.
- حساب المدير الرئيسي وحماية تهيئة أول مدير وتغيير كلمة المرور المؤقتة أول دخول.
- صلاحيات منفصلة للموظفين، وسجل تدقيق، وتغذية نشاط لحظية للمدير.
- مالية وفواتير ومدفوعات جزئية واستردادات ومصروفات ودفتر نقدية وتسويات موردين.
- مخزون ودفعات وصلاحية وFEFO وتحويلات وحدات العبوات.
- إصدار فاتورة مرتبطة بصنف مخزون: خصم ذري للدفعات، منع الرصيد غير الكافي، idempotency عند إعادة الطلب، حفظ allocations والعبوة وسجل التدقيق.
- Desktop يدعم اختيار وحدة أساسية أو عبوة محولة عند ربط بند الفاتورة بالمخزون؛ السعر الافتراضي للعبوة يقترح من سعر الوحدة الأساسية × معامل التحويل، ويمكن تعديله.
- النسخ المحلي المشفر لقاعدة البيانات والمرفقات، واختبار الاستعادة.
- سكريبت Local يجهز PostgreSQL 17 وFastAPI في Task Scheduler، يوقف الخدمة القديمة قبل الترحيلات، وينتظر health readiness لقاعدة البيانات والتخزين.
- Windows Installer بنجاح 6/6.

## 4. Local

الكود والإعداد قريبان من الاكتمال، لكن التجربة الميدانية لم تحدث بعد. المتبقي:
- تثبيت السيرفر على Windows 10/11.
- اختبار Docker Compose ومسار PostgreSQL موجود.
- اختبار Task Scheduler بعد إعادة التشغيل.
- TLS وشهادة موثوقة وFirewall/ACLs.
- جهازان عميل على LAN، واختبار انقطاع/عودة الشبكة.
- استعادة نسخة من وسيط منفصل.

لذلك جاهزية تجربة Local ببيانات وهمية مقدرة بنحو **78%**، وليست اعتمادًا ميدانيًا.

## 5. Supabase / Cloud

تم التحقق من المشروع:
- `ACTIVE_HEALTHY`، PostgreSQL 17.12، منطقة `eu-central-1`.
- 37 جدولًا في public، RLS على 37/37، و37 سياسة حماية.
- ثلاث migrations.
- Storage buckets خاصة: medical-attachments (25 MiB)، profile-photos (5 MiB)، user-profile-photos (5 MiB).
- Security Advisor بلا lints أمنية عند آخر فحص.
- لا توجد بيانات عيادة ولا مستخدمون؛ المدير الأول لم ينشأ.

المتبقي:
- لا يوجد FastAPI service منشور ومتصّل بـSupabase end-to-end.
- اختبار Desktop login/bootstrap والصلاحيات وعمليات Storage فعليًا لم يجر بعد.
- Cloud database + private Storage backup/restore غير منفذ، ومقفول بأمان في API حتى تنفذ الحزمة كاملة.
- خدمات Render غير منشأة؛ أي إنشاء لخدمة/DB قد يرتب تكلفة ويتطلب موافقة مسبقة.

## 6. Hybrid / Sync / Failover

لم تُنفذ بعد:
- مزامنة Local↔Cloud.
- Outbox / cursors / retry / idempotency replay.
- tombstones ومزامنة المرفقات مع استئناف النقل.
- شاشة التعارضات وحسمها بمراجعة المدير.
- التحويل من Local إلى Cloud والرجوع.
- automatic failover وrollback.

يجب إكمال Local وCloud backup/restore قبل هذه المرحلة.

## 7. الإضافات المتبقية

- حركات عكسية مخزنية آمنة عند إلغاء/استرداد فاتورة؛ لا تعاد الأدوية المفتوحة أو غير الصالحة للمخزون تلقائيًا.
- دمج سجلات المالك والحيوان المكررة بمراجعة المدير.
- تدفقات الموافقة والطوارئ.
- دعم سريري نوعي بمراجع يراجعها طبيب بيطري.
- تقارير A4 وإيصالات وطباعة ومراجعة RTL وEnglish/LTR.

## 8. نسب التقدم الإجمالية

تقديرات هندسية حسب نطاق الطلب:
- الوظائف الأساسية الطبية والإدارية: 85%.
- الهوية والصلاحيات والتدقيق: 92%.
- Desktop ومثبت Windows: 98%.
- Local code/setup: 85%، لكن القبول الميداني لم يكتمل.
- Supabase foundation: 65%.
- Cloud runtime end-to-end: 10%.
- النسخ والاستعادة المحلية: 90%.
- Cloud backup/restore: 0%.
- Hybrid + sync + conflicts: 0%.
- Failover: 0%.
- قبول عيادة فعلية: 10%.

**التقدم المجمّع التقريبي:**
- Local trial ببيانات وهمية: **78%**.
- النسخة النهائية الكاملة Local + Cloud + Hybrid + Sync + Failover: **58%**.

هذه تقديرات، وليست قياسًا آليًا ولا شهادة إنتاج.

## 9. حدود التغييرات

- كل العمل على فرع الاحتياطي.
- لم يتم تعديل `main` أو دمج PR #2.
- لم يتم إنشاء خدمة Render أو نشرها.
- لم يتم تعديل schema/data في Supabase أثناء هذا التنفيذ.
- لا توجد بيانات عيادة أو حساب مدير أول.
- PR #2 يظل Draft حتى اكتمال قبول Local/Cloud وبقية المراحل ومراجعة المستخدم.
