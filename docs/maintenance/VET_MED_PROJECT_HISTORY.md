# Vet_Med — السجل التاريخي للمشروع من أول Commit إلى إغلاق V1

**تاريخ إعداد السجل:** 20 ديسمبر 2026  
**المستودع:** [veterinarydev-png/Ved_Med](https://github.com/veterinarydev-png/Ved_Med)  
**نطاق السجل:** تاريخ GitHub المتاح للمستودع الأساسي، ثم أعمال إغلاق V1 التي ستُضاف زمنيًا حتى نهاية المراجعة.

> السجل يستند إلى 362 commit مرئية في تاريخ المستودع عند إعداد الوثيقة. التواريخ أدناه هي تواريخ GitHub UTC. يصف السجل مراحل التطور والقرارات والاختبارات؛ ولا يعني أن كل commit اجتاز اختبارًا مستقلًا.

## 1. البداية — 22 نوفمبر 2026

- أول Commit: `640f240bdffcd2c655b36b58470e27d50f5c25f2` — `Initial commit`.
- انطلق المشروع من baseline أولي لإدارة العيادة، مع خطة استيراد source snapshot وضبط CI.
- خلال اليوم ظهرت مهام توثيق المعمارية والتحقق من source snapshot وإضافة أيقونة Windows وبناء واجهة أولية.
- بدأ تثبيت قاعدة العمل المالية على الجنيه المصري EGP بدل ترك العملات قابلة للتغيير.

## 2. بناء الوظائف السريرية والواجهة — 23 نوفمبر 2026

- تطوير التفاعلات الديناميكية في واجهة العيادة وإكمال تدفقات الواجهة.
- إضافة Patient Timeline لعرض التسلسل الطبي.
- إضافة تدفقات المخزون والدفعات وصرف FEFO.
- إضافة إدارة النسخ الاحتياطي داخل التطبيق وتحسينات الاستعادة.
- استقرار baseline للإصدار 0.4.14.
- هذه المرحلة نقلت التطبيق من هيكل أولي إلى تدفقات سريرية وإدارية قابلة للاختبار.

## 3. قاعدة البيانات والنسخ الاحتياطي والمخزون — 24 نوفمبر 2026

- إضافة اختبارات قبول PostgreSQL للنسخ الاحتياطي والاستعادة.
- توسيع إدارة المخزون وربط الدفعات وسجل الحركة.
- تثبيت الفصل بين قاعدة البيانات المحلية/بيئة الاختبار وبين نموذج PostgreSQL للإنتاج.

## 4. المالية والمرفقات وسجل التدقيق — 26 إلى 28 نوفمبر 2026

- إضافة تسوية أرصدة الموردين إلى دفتر النقدية.
- دمج أعمال الفواتير والمخزون وتحسين معاينة المرفقات الطبية.
- دمج PR #14 وPR #15 وPR #21 في الفروع الرئيسية حسب سجل Git.
- إضافة تحويل وحدات العبوات إلى الوحدات الأساسية، مع الحفاظ على snapshots التاريخية.
- توسيع حماية سجل التدقيق والعمليات المالية والمخزنية.
- تحديث التوثيق لتوضيح خصائص 0.4.21 والوظائف المدمجة.

## 5. حساب المدير وسياسة الدخول — 5 ديسمبر 2026

- دمج PR #23 الخاص بحساب المدير الأساسي وسياسة كلمة المرور عند أول تسجيل دخول.
- تثبيت أن إنشاء حسابات العاملين يتم بواسطة المدير، وليس بالتسجيل العام.
- استمرار تحسين مسارات الدخول والجلسات والصلاحيات.

## 6. تجهيز Local V1 على Windows وLAN — 6 إلى 8 ديسمبر 2026

- تطوير إعداد الخادم المحلي لأول مرة على Windows.
- تجهيز PostgreSQL 17 معزولًا ومخصصًا لـ Vet med.
- إضافة ربط أجهزة العملاء عبر LAN باستخدام HTTPS.
- إضافة إنشاء شهادات CA وشهادة الخادم وتثبيت CA على أجهزة العملاء.
- تطوير مهمة تشغيل API تلقائيًا عند إقلاع Windows.
- تحسين التثبيت والتحديث وحماية ملفات الإعدادات والأسرار.
- إضافة اختبارات قبول Windows وPostgreSQL والنسخ الاحتياطي.
- في 7 ديسمبر كان هناك نشاط مكثف (105 commits في التاريخ المتاح لذلك اليوم)، شمل تثبيت مسارات Windows والتشغيل والخدمة والاختبارات.

## 7. تدعيم الأمان والاعتمادية — 9 ديسمبر 2026

شهد هذا اليوم 52 commit في السجل، وشملت الأعمال:
- حماية سجل التدقيق ونطاق بيانات المريض والصلاحيات.
- إعادة التحقق من الجلسة أثناء بث سجل النشاط وإيقاف البث عند سحب الصلاحية.
- تطبيع أسماء المستخدمين ومقارنة انتهاء الجلسات باستخدام UTC.
- تقوية التحقق من أصل API وHTTPS وطلبات same-origin.
- حماية رفع المرفقات والنسخ الاحتياطي.
- تنظيم أقفال SQLite للكتابة وسجل التدقيق والنسخ الاحتياطي والمرفقات.
- اختبارات تراجع لحالات التزامن والحذف والخصوصية.
- في نهاية هذه المرحلة أزيل Workflow من المستودع الأساسي واتجهت سياسة CI إلى استخدام مستودع اختبار منفصل. لذلك لم يعد main يحتوي GitHub Actions.

## 8. تحسينات Local V1 النهائية — 11 ديسمبر 2026

- Commit: `53cbf68bb456688c1a9746b190d2de67b90bb4cf`.
- تحسين النسخ الاحتياطي وTLS وقبول Windows.
- رسالة commit توضح أن المصدر استند إلى إصلاحات جرى التحقق منها في Test Mirror run #22 (7/7 jobs).
- بقيت اختبارات جهاز LAN الثاني وإعادة تشغيل Windows/التعافي بوابات منفصلة.

## 9. اعتماد snapshot المرشح — 12 ديسمبر 2026

- آخر Commit على main عند بدء مراجعة 20 ديسمبر:
  `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8`.
- الرسالة: `chore: adopt the 7/7 validated Vet_Med source snapshot`.
- نسخة المصدر: 0.4.21 candidate.
- اختبار المرآة الموثق: run #49002792852، نجاح 7/7 وظائف و223 اختبار Backend، على commit المرآة `c66141b30c02b9b22b5ab15d42ab8abf6071167de69ec4c4f5152f45d7840005`.
- تمت مطابقة محتوى 13 ملفًا حرجًا بين main والمرآة ووجدت متطابقة. هذه المطابقة لا تثبت تطابق جميع الملفات الـ138، ولا تحوّل اختبار المرآة إلى اختبار مباشر لـSHA الأساسي.
- آخر مثبت منشور ظل v0.4.20؛ و0.4.21 بقي مرشح مصدر.

## 10. التوثيق والاختبارات بعد اعتماد snapshot — 14 ديسمبر 2026

- PR #39 فتح لتوثيق Local V1 validation baseline؛ بقي مفتوحًا وغير مدمج عند بدء هذه المراجعة.
- شغل Test Mirror run #49421785366 على فرع `validation/v1-production-hardening-2026-12-15`.
- نجحت ست وظائف، وفشلت وظيفة Windows first-run أثناء تثبيت اعتماديات API.
- سجل الخطأ يحدد السبب: `uvloop does not support Windows` بعد محاولة تثبيت `uvicorn[standard]`.
- هذا الفشل يوضح أن نجاح run #49002792852 لا يغطي كل التغييرات اللاحقة أو كل سيناريوهات Windows.

## 11. بدء مراجعة إغلاق V1 — 20 ديسمبر 2026

- تم التحقق من أن `veterinarydev-png/Ved_Med` عام وأن main عند SHA `1c72be72...`.
- تمت مراجعة BUILD_STATUS وREADME وRELEASE_MANIFEST وArchitecture وSecurity Notes ودليل تجربة العيادة.
- تم رصد اختلاف تواريخ الوثائق: BUILD_STATUS لقطة 9 ديسمبر، وBASELINE_STATUS وFINAL_FIVE_REVIEWS وثيقتان تاريخيتان من 0.4.11، ودليل العيادة يتضمن نتائج قديمة يجب مزامنتها.
- تمت مقارنة محتوى 13 ملفًا حرجًا بين الأساسي والمرآة؛ جميعها متطابقة.
- تم إنشاء فرع العمل `audit/v1-readiness-2026-12-20` من main دون تعديل main.
- تم تعديل `apps/server/requirements.txt` لفصل Uvicorn حسب النظام، وإضافة اختبار عقدي في `apps/server/tests/test_local_installer_contract.py` يمنع رجوع uvloop على Windows.
- Commit الإصلاح: `9fa3fe8820d013c69a3fb49100a2f02691357021`.
- أُنشئ تقرير المراجعة الحي وسجل التاريخ، ويُحدّثان بعد كل مهمة بنتائجها وSHA والروابط.
- أُضيف Workflow قبول V1 إلى `.github/workflows/vetmed-v1-acceptance.yml` على فرع العمل، مع اختبارات Python 3.12/3.14 وPostgreSQL 17 وWindows وdependency audits.
- Commits: `e92447ee41ac43d4512da90e26628b9e46893cde`، ثم إصلاح تجميع نتائج الـGate في `4b5a3cab761eef31df17c9225c603471dafcf7b5`.
- تشغيل Actions: [#50684743915](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50684743915) — فشل.
- 223 اختبار Backend نجح واختبار واحد فشل بسبب مرجع قديم إلى `windows-release.yml`.
- Python 3.14 كشف استخدام `asyncio.iscoroutinefunction` المهمل.
- `npm audit` كشف ثغرات حرجة في Vite 6.3.5 وlaunch-editor.
- `pip-audit` كشف 49 finding في cryptography 46.0.7 وPillow 12.3.0.
- PostgreSQL 17 migrations/append-only/runtime role، concurrency، encrypted backup/restore، وWindows Server 2025 protection نجحت جميعها.
- Windows NSIS/first-run لم يبدأ بسبب فشل الوظائف السابقة.
- تم رفع cryptography إلى 50.0.0 وPillow إلى 13.0.0 وVite إلى 6.4.6.
- تم استبدال `asyncio.iscoroutinefunction` بالدالة القياسية `inspect.iscoroutinefunction` لتفادي تحذير Python 3.14.
- تم تحديث اختبار العقد ليتحقق من اسم Workflow الجديد وإضافة اختبارات تمنع رجوع المشاكل.
- Commit الإصلاحات: `d20e04e16f65d96b2c988fbb8f520a6f9a62b8f3`.
- Run #50685158988: 226/226 Backend tests نجحت على Python 3.12 و3.14؛ frontend build وnpm audit وpip-audit وPostgreSQL 17 migration/concurrency/backup-restore وWindows2025 protection كلها نجحت.
- Windows Server 2022 baseline، PostgreSQL installer checksum، FlaUI build، وPowerShell syntax نجحت. فشل NSIS build لأن package.json يتطلب Vite 6.4.6 بينما package-lock ما زال 6.3.5.
- تم توليد lockfile محدث كـ artifact `17389214794` (SHA-256 `cf6a8e48e6e3148437276c86e5fd7e429025478e7b24a0140fed012cf874500a`).
- أضيفت وظيفة `lockfile-sync` لتثبيت lockfile في فرع العمل قبل Windows packaging، مع تمرير SHA الناتج إلى وظيفة Windows.
- أضيفت معالجة 30 يومًا لمحاولات الدخول القديمة على دفعات لا تتجاوز 500 سجل، وفهرس IP، واختبار retention.
- أضيف ASGI middleware لحدود أجسام طلبات رفع المرفقات والصور قبل multipart spooling، مع اختبارات لطلبات Content-Length وchunked والحدود المختلفة.
- أضيفت migration `0016_login_attempt_ip_index`.
- تمت مراجعة سكربتات القبول واكتشاف أنها ما زالت تشترط Alembic head 0015؛ تم تحديث `check-postgres-acceptance.py` و`check-postgres-backup-restore.py` إلى 0016.
- Commit: `b46cb280f3dfb85ec22c69b719ca39874a2ae0b4`.
- Commits: `fdf543cdf6379c19f41b9fb07d7190e49c3dd8c9` للكود و`c948ab377cdfc978376174627e37f9e434887086` للـ CI. النتائج الآلية ستضاف بعد اكتمال التشغيل.

## 12. الحالة عند إعداد هذه الوثيقة

- main لم يتغير بسبب هذه المراجعة.
- فرع العمل مخصص للإصلاحات والـCI والتوثيق.
- لا توجد موافقة إنتاج أو اعتماد لاستخدام بيانات مرضى حقيقية.
- بوابات الميدان (LAN حقيقية، reboot كامل، restore على وسيط منفصل، الطباعة وقبول الطبيب) لا يمكن إثباتها من GitHub Actions وحدها.

## 13. سجل الالتزامات الكامل

تم إرفاق `VET_MED_COMMIT_HISTORY.csv` ويحتوي **كل 362 commit** الظاهرة في تاريخ `main` وقت بدء المراجعة، من أول commit في 22 نوفمبر 2026 حتى SHA `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8` في 12 ديسمبر 2026. يتضمن CSV: SHA كامل، التاريخ UTC، حساب واسم المؤلف، حساب المرسل، رسالة commit، ورابط commit. أما commits فرع المراجعة بعد 20 ديسمبر فتظل موثقة زمنيًا في هذا الملف.

## 14. قائمة الاختبار الميداني

تمت إضافة `VET_MED_FIELD_ACCEPTANCE_CHECKLIST.md` لتوثيق اختبار الجهاز الحقيقي، شبكة جهازين، النسخ والاستعادة على وسيط/جهاز منفصل، سير العمل في العيادة، واعتماد الطبيب قبل تحويل V1 إلى النظام الأساسي.

## 15. نتيجة القبول الآلي النهائي

- Run #50686135217 انتهى **success**، والـRelease Gate أكد: `All automated V1 acceptance jobs passed.`
- 231/231 Backend على Python 3.12 و231/231 على Python 3.14.
- Frontend typecheck/build وnpm audit وpip-audit نجحت.
- PostgreSQL 17 migration إلى 0016، runtime role isolation، concurrency، encrypted backup/restore، وسلامة attachments وAudit hash chain نجحت.
- Windows Server 2025 protection نجحت؛ Windows Server 2022 NSIS build وinstall/launch/UI smoke/uninstall وclean first-run PostgreSQL/API/TLS provisioning نجحت.
- Windows job checked out SHA `6c784c5e0f9f255a6cb49dc1eb6208b8fa4f0364`; workflow event SHA `c052c5523b164cdd4cf66bc48370bc8e8367b80d`.
- Artifact `vet-med-v1-installer-8.zip` ID `17390946183` يحتوي مثبت 0.4.21 وmanifest.
- SHA-256 المثبت: `BE006B5CE3B8F4EB912ADC4438AAD636982B9A59A15FB83E314D0432F5F0C4C2`. الملف غير موقّع Authenticode.
- اعتماد CI لا يلغي اختبارات الميدان؛ قائمة القبول الميداني مرفقة.
- لم يُختبر التثبيت الأولي دون إنترنت؛ الإعداد الأول ينزّل مثبتات Python/PostgreSQL الرسمية ما لم تكن مجهزة مسبقًا. يجب اختبار هذا المسار في العيادة.

## 16. Pull Request المراجعة

- فُتح PR #40: [V1 readiness audit: security hardening and automated acceptance](https://github.com/veterinarydev-png/Ved_Med/pull/40).
- Base: `main` SHA `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8`.
- Head: `audit/v1-readiness-2026-12-20`؛ SHA الحي يظهر في PR #40.
- 22 ملفًا متغيرًا؛ العدد الحي للـcommits والتغييرات يظهر في PR #40.
- PR مفتوح وmergeable ولم يتم دمجه؛ main بقي دون تغيير. السبب: الإبقاء على مراجعة المستخدم قبل الدمج.

## 17. سجل التحديثات اللاحقة

| التاريخ | المهمة | SHA / PR | النتيجة |
|---|---|---|---|
| 20-12-2026 | بدء المراجعة، تثبيت خط الأساس، وإنشاء فرع العمل | main `1c72be72...` | اكتشاف عطل uvloop وتوثيق فجوات القبول |
| 20-12-2026 | إصلاح اعتماد Uvicorn وإضافة اختبار regression | `9fa3fe8820d013c69a3fb49100a2f02691357021` | committed؛ CI على الفرع بدأ لاحقًا |
| 20-12-2026 | إضافة Workflow قبول V1 وتصحيح الـGate | `e92447ee...` / `4b5a3cab...` | Run #50684743915 فشل وكشف العوائق؛ 4 وظائف PostgreSQL/Windows نجحت |
| 20-12-2026 | تحليل نتائج أول CI | Run `50684743915` | 223 Backend passed + اختبار قديم واحد فشل؛ dependency audits وPython 3.14 تحتاج إصلاحًا |
| 20-12-2026 | إصلاحات dependency audit وPython 3.14 واختبار Workflow | `d20e04e16f65d96b2c988fbb8f520a6f9a62b8f3` | 226/226 Python 3.12 و3.14؛ dependency audits وPostgreSQL نجحت؛ lockfile منع Windows build |
| 20-12-2026 | إضافة upload-body limits وlogin-attempt retention وفهرس IP | `fdf543cdf6379c19f41b9fb07d7190e49c3dd8c9` | committed؛ ينتظر CI |
| 20-12-2026 | إضافة lockfile-sync إلى GitHub Actions | `c948ab377cdfc978376174627e37f9e434887086` | Workflow محدث؛ تشغيل جديد قيد التنفيذ |
| 20-12-2026 | تحديث سكربتات PostgreSQL إلى Alembic head 0016 | `b46cb280f3dfb85ec22c69b719ca39874a2ae0b4` | scripts متزامنة مع migration الجديدة |
| 20-12-2026 | إصلاح lockfile-sync ليتعامل مع تقدم الفرع | `32c87d1370651b415a329bc96247e22f7967ba3c` | fetch/rebase قبل push؛ تم اعتماد lockfile في commit `1369a6f7ae00a4171ba0200c1b69289289d8b6ab` |
| 20-12-2026 | جعل migration 0016 idempotent | `c052c5523b164cdd4cf66bc48370bc8e8367b80d` | منع DuplicateTable عند وجود index من metadata bootstrap |
| 20-12-2026 | القبول الآلي النهائي | Run `50686135217` | 11/11 jobs ناجحة؛ 231/231 Backend على Python 3.12 و3.14؛ PostgreSQL 17 وWindows first-run نجحا |
| 20-12-2026 | بناء المثبت المرشح | Artifact `17390946183` | 0.4.21؛ SHA-256 `BE006B5CE3B8F4EB912ADC4438AAD636982B9A59A15FB83E314D0432F5F0C4C2`؛ غير موقّع |
| 20-12-2026 | توثيق تاريخ المشروع وقائمة الميدان | `VET_MED_COMMIT_HISTORY.csv` و`VET_MED_FIELD_ACCEPTANCE_CHECKLIST.md` | CSV يحوي 362 commit من main؛ قائمة منفصلة لاختبارات العيادة |
| 20-12-2026 | فتح PR للمراجعة دون دمج | [PR #40](https://github.com/veterinarydev-png/Ved_Med/pull/40) | مفتوح وmergeable؛ main بقي دون تغيير |
| 20-12-2026 | تحديث وثائق الحالة والأمان والإصدار | `BUILD_STATUS.md`, `SECURITY_NOTES.md`, `RELEASE_MANIFEST.md`, `CLINIC_TRIAL_AR.md` | تحديث الحالة بعد نجاح CI، وتوضيح أن offline first-run لم يُختبر |


## تحديث تدقيق 21 ديسمبر 2026

- تم التحقق من PR head `6c9c796be9d05867d0330a8fc4ba70c1cbd32601` مع Run [#50688119398](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50688119398): 11/11 jobs ناجحة على نفس الـSHA.
- Backend: 231/231 على Python 3.12 و231/231 على Python 3.14.
- أحدث مثبت: Artifact `vet-med-v1-installer-15.zip` ID `17391383719`، SHA-256 للمثبت `959647E2FEC7FFC14357DFEB1A8DD2EEC84759FB498920F47452F5494A496C72`، وmanifest SHA-256 `2d8c099e13a9fdb63b7fb31c85992a7672d1a8e432cca13c5b8ab9fdbfd68386`.
- لا يتضمن Workflow الحالي CodeQL/SAST أو secret scanning أو `cargo audit` أو بوابة coverage أو soak/load طويل؛ لا تعتبرها من الاختبارات المنفذة.
