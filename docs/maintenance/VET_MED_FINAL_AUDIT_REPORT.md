# Vet_Med V1 — تقرير المراجعة والاختبارات النهائي (سجل حي)

**تاريخ بدء المراجعة:** 20 ديسمبر 2026  
**المستودع المعتمد:** [veterinarydev-png/Ved_Med](https://github.com/veterinarydev-png/Ved_Med)  
**الفرع الأساسي عند بدء المراجعة:** `main`  
**SHA الأساسي قبل التعديلات:** `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8`  
**فرع العمل:** `audit/v1-readiness-2026-12-20`  
**الغرض:** إغلاق فجوات V1 المحلي قبل تجربة العيادة. هذا التقرير لا يمنح اعتمادًا طبيًا أو تشغيليًا قبل اجتياز بوابات القبول.

> هذا الملف سجل حي. يضاف إليه تحديث بعد كل مهمة، مع التاريخ والسبب والدليل والنتيجة. لا يُسجل أي اختبار على أنه ناجح دون نتيجة فعلية من أداة الاختبار.

## 1. ملخص الحالة قبل بدء العمل — 20 ديسمبر 2026

| البند | الحالة المرصودة قبل العمل | الدليل |
|---|---|---|
| المستودع الأساسي | Public، والفرع الافتراضي main | بيانات GitHub للمستودع |
| SHA الحالي | `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8` | main branch API |
| نسخة المصدر | 0.4.21 candidate | README وBUILD_STATUS |
| آخر مثبت منشور | 0.4.20 | RELEASE_MANIFEST |
| قرار الإنتاج | NOT APPROVED؛ بيانات وهمية فقط | BUILD_STATUS بتاريخ 9 ديسمبر |
| GitHub Actions في الأساسي | لا يوجد `.github/workflows` على main | فحص شجرة الملفات و404 للمجلد |
| أحدث تشغيل Actions في الأساسي | آخر السجلات الظاهرة من 9 ديسمبر، وفاشلة | Actions runs |
| آخر تشغيل ناجح موثق على المرآة | Run #49002792852 بتاريخ 12 ديسمبر، 7/7 وظائف، 223 اختبار Backend | [Run #49002792852](https://github.com/inkstick339-spec/Test2_ved_med/actions/runs/49002792852) |
| أحدث تشغيل مرآة قبل المراجعة | Run #49421785366 بتاريخ 14 ديسمبر؛ 6 وظائف ناجحة وWindows first-run فاشل | [Run #49421785366](https://github.com/inkstick339-spec/Test2_ved_med/actions/runs/49421785366) |
| SHA الأساسي مقابل المرآة | تمت مطابقة محتوى 13 ملفًا حرجًا، وكلها متطابقة؛ لا يثبت ذلك تطابق كل الملفات | مقارنة محتوى الملفات الـ13 المذكورة في سجل baseline |
| اختبارات الميدان | غير مثبتة | BUILD_STATUS وCLINIC_TRIAL_AR |

## 2. نتائج المراجعة الأولية

### 2.1 عطل مثبت — تثبيت اعتماديات Windows

**الدرجة:** مانع تشغيلي لبوابة first-run على Windows.  
**الدليل:** سجل وظيفة Windows first-run في Run #49421785366 بتاريخ 14 ديسمبر 2026.

ظهر الخطأ:
`RuntimeError: uvloop does not support Windows at the moment`

السبب: ملف `apps/server/requirements.txt` كان يطلب `uvicorn[standard]` على كل الأنظمة؛ هذه الإضافة جلبت uvloop أثناء تثبيت بيئة Python على Windows 2022/3.14.11، ففشل تثبيت اعتماديات API قبل بدء الخدمة.

**الإجراء المقرر والمنفذ في فرع العمل:** استخدام `uvicorn[standard]` على الأنظمة غير Windows، و`uvicorn` الأساسي على Windows، مع اختبار عقدي يمنع رجوع الخطأ.

### 2.2 فجوة CI على المستودع الأساسي

- المستودع الأساسي لا يحتوي Workflow حاليًا؛ لذلك لا توجد نتيجة حديثة تثبت SHA الأساسي الحالي.
- المرآة تحتوي Workflow متكاملًا، لكن لا ينبغي اعتبار نتائجها تلقائيًا اختبارًا لكل ملفات الأساسي.
- سيتم نقل بوابات التحقق المطلوبة إلى Workflow على فرع العمل في المستودع الأساسي، ثم تشغيله على SHA الفرع نفسه.
- لن يُنشأ Release أو Tag إنتاجي من هذا العمل.

### 2.3 نتائج أول تشغيل CI على المستودع الأساسي

**Run #50684743915 — SHA `4b5a3cab761eef31df17c9225c603471dafcf7b5` — 20 ديسمبر 2026 — FAILED.**

| Job | النتيجة | الملاحظة |
|---|---|---|
| Frontend typecheck/build | Build ناجح | TypeScript وVite build نجحا؛ `npm audit` أوقف الوظيفة بسبب ثغرات حرجة في Vite 6.3.5 وlaunch-editor |
| Backend Python 3.12 | فشل | 223 اختبارًا نجحوا، واختبار واحد فشل لأنه ما زال يبحث عن `.github/workflows/windows-release.yml` الذي أُزيل من الأساسي؛ يجب تحديثه إلى Workflow الجديد |
| Backend Python 3.14 | فشل | `asyncio.iscoroutinefunction` أصدر DeprecationWarning أثناء استيراد التطبيق، وتحويل التحذيرات إلى أخطاء أوقف جمع الاختبارات |
| Python dependency audit | فشل | 49 finding في حزمتين: cryptography 46.0.7 وPillow 12.3.0؛ الإصلاحات المتاحة تتطلب cryptography 50.0.0 وPillow 13.0.0 |
| PostgreSQL 17 migrations/append-only/runtime role | نجاح | كل الخطوات نجحت |
| PostgreSQL 17 concurrency | نجاح | اختبار FEFO وتسويات الموردين ومدفوعات الفواتير نجح |
| PostgreSQL 17 encrypted backup/restore | نجاح | النسخ والاستعادة والتحقق نجحت |
| Windows Server 2025 protection | نجاح | الحماية من استبدال PostgreSQL غير المُدار نجحت |
| Windows installer/first-run | skipped | لم يبدأ لأن الوظائف السابقة المطلوبة فشلت |
| V1 release gate | فشل | النتيجة التجميعية صحيحة: لا اعتماد قبل إصلاح الفجوات |

**الاستنتاج:** لم يصل الإصدار إلى بوابة Windows first-run بعد. الاختبارات الثلاثة الخاصة بـ PostgreSQL وWindows 2025 اجتازت، لكن لا يوجد نجاح كامل للـ CI.

### 2.4 تعارض/تقادم في التوثيق

- `BUILD_STATUS.md` لقطة بتاريخ 9 ديسمبر 2026.
- `docs/CLINIC_TRIAL_AR.md` يحتوي إشارات قديمة إلى Workflow #131 و86 اختبار Backend وإصدارات PR سابقة.
- `docs/BASELINE_STATUS.md` و`docs/FINAL_FIVE_REVIEWS.md` وثائق تاريخية لإصدار 0.4.11، وليست حالة الإصدار الحالي.
- يلزم توحيد هذه الوثائق بعد ظهور نتائج التشغيل الجديد، مع الحفاظ على كون الوثائق التاريخية سجلًا للتاريخ لا وصفًا للحالة الحالية.

## 3. سجل المهام — يحدّث بعد كل مهمة

### المهمة 0 — جمع خط الأساس

- **التاريخ:** 20 ديسمبر 2026
- **الحالة:** مكتملة.
- **ما تم:** قراءة بيانات المستودع والفرع وملفات الحالة والإصدار؛ قراءة شجرة الملفات (138 ملفًا أساسيًا)؛ قراءة سجل الالتزامات (362 commit من 22 نوفمبر إلى 12 ديسمبر)؛ فحص PRs المفتوحة وتشغيلات Actions؛ مقارنة محتوى 13 ملفًا حرجًا بين الأساسي والمرآة.
- **السبب:** تثبيت SHA والحالة الحقيقية قبل أي تعديل، وتجنب نسبة اختبارات مرآة إلى كود مختلف.
- **النتيجة:** تم تحديد عطل Windows first-run بسبب uvloop، وغياب CI على الأساسي، وتقادم بعض الوثائق.
- **التعديل على main:** لا يوجد.

### المهمة 1 — إصلاح اعتماد Uvicorn على Windows

- **التاريخ:** 20 ديسمبر 2026
- **الحالة:** مكتملة كتعديل؛ التحقق الآلي قيد التشغيل.
- **الملفات:** `apps/server/requirements.txt`، `apps/server/tests/test_local_installer_contract.py`.
- **التغيير:** فصل اعتماد Uvicorn حسب النظام؛ standard extras على POSIX وUvicorn الأساسي على Windows؛ إضافة اختبار عقدي.
- **السبب:** إزالة سبب الفشل المسجل في Windows first-run قبل إعادة التشغيل.
- **Commit:** `9fa3fe8820d013c69a3fb49100a2f02691357021`.  
**نتيجة الاختبار:** لم تُسجل بعد؛ لا يُعد الإصلاح مقبولًا حتى ينجح CI على SHA هذا الفرع.

### المهمة 2 — تجهيز CI على المستودع الأساسي

- **التاريخ:** 20 ديسمبر 2026
- **الحالة:** Workflow أضيف وشُغّل؛ التشغيل الأول فشل وكشف فجوات إضافية.
- **الملف:** `.github/workflows/vetmed-v1-acceptance.yml`.
- **Commits:** `e92447ee41ac43d4512da90e26628b9e46893cde` ثم تصحيح تجميع النتائج `4b5a3cab761eef31df17c9225c603471dafcf7b5`.
- **التشغيل:** [Run #50684743915](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50684743915) فشل؛ التشغيل السابق #50684718952 أُلغي أثناء تصحيح Workflow ولا يُحسب نتيجة اختبار.
- **ما يغطيه:** Frontend build + npm audit، Backend على Python 3.12 و3.14، pip-audit، PostgreSQL 17 migrations/append-only/runtime role، concurrency، backup/restore، Windows PostgreSQL protection، NSIS/FlaUI/first-run، وGate تجميعي نهائي.
- **السبب:** تشغيل بوابات القبول على SHA من المستودع الأساسي بدل الاعتماد على المرآة فقط.

### المهمة 3 — تحليل فشل أول CI

- **التاريخ:** 20 ديسمبر 2026
- **الحالة:** مكتملة؛ الإصلاحات التالية محددة.
- **الدليل:** Run #50684743915 وسجلات الوظائف.
- **ما كشفه:** 223 اختبار Backend ناجح + اختبار قديم واحد فشل بسبب مسار Workflow؛ Python 3.14 كشف deprecated API؛ npm audit كشف Vite/launch-editor؛ pip-audit كشف 49 finding في cryptography وPillow.
- **الوظائف الناجحة:** PostgreSQL 17 migrations/append-only/runtime role، concurrency، encrypted backup/restore، Windows Server 2025 protection.
- **الوظائف التي لم تعمل:** Windows NSIS/first-run skipped بسبب اعتمادها على نجاح بقية البوابات.
- **سبب الفعل:** تحويل فشل CI إلى قائمة إصلاحات قابلة للتنفيذ بدل تخفيض مستوى الاختبارات أو تجاهل التحذيرات.

### المهمة 4 — إصلاحات CI بعد التشغيل الأول

- **التاريخ:** 20 ديسمبر 2026
- **الحالة:** committed؛ ينتظر التشغيل الجديد.
- **Commit:** `d20e04e16f65d96b2c988fbb8f520a6f9a62b8f3`.
- **التغييرات:** رفع cryptography إلى 50.0.0، وPillow إلى 13.0.0، وVite إلى 6.4.6؛ استبدال asyncio.iscoroutinefunction بالدالة القياسية iscoroutinefunction من inspect؛ تحديث اختبار عقد Windows ليتحقق من Workflow الجديد؛ إضافة اختبارات regression لاعتماديات الأمان وتحذير Python 3.14.
- **Lockfile:** Workflow يولد package-lock جديدًا ويرفعه كـ Artifact مؤقتًا؛ سيُعتمد داخل المستودع ثم يُعاد تشغيل CI على SHA الذي يحتويه.
- **السبب:** معالجة الثغرات التي كشفها npm audit وpip-audit وإزالة deprecated API وإصلاح اختبار مرتبط باسم Workflow القديم.

### المهمة 5 — إعادة تشغيل CI بعد إصلاحات الاعتماديات وPython

- **التاريخ:** 20 ديسمبر 2026
- **Run:** [#50685158988](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50685158988)
- **SHA المختبر:** `d20e04e16f65d96b2c988fbb8f520a6f9a62b8f3`.
- **الحالة:** فشل جزئي؛ كل بوابات Linux وPostgreSQL نجحت، وفشل Windows build بسبب lockfile لم يُحدّث بعد.

| الاختبار | النتيجة |
|---|---|
| TypeScript + Vite production build | نجاح |
| npm audit بعد Vite 6.4.6 | نجاح |
| pip-audit بعد cryptography 50 وPillow 13 | نجاح |
| Backend Python 3.12 | 226/226 نجاح |
| Backend Python 3.14 مع التحذيرات كأخطاء | 226/226 نجاح |
| SQLite migrations | نجاح |
| PostgreSQL 17 migrations/append-only/runtime role | نجاح |
| PostgreSQL 17 concurrency | نجاح |
| PostgreSQL 17 encrypted backup/restore | نجاح |
| Windows Server 2025 PostgreSQL protection | نجاح |
| Windows Server 2022 baseline، PostgreSQL installer checksum، toolchains، FlaUI build، PowerShell parser | نجاح |
| Windows NSIS build | فشل قبل البناء؛ `npm ci` وجد package.json على Vite 6.4.6 وpackage-lock على 6.3.5 |
| Install/launch/uninstall/first-run | لم تبدأ بسبب فشل بناء المثبت |

**Lockfile artifact:** تم توليد package-lock جديد يحوي Vite 6.4.6 ورفعه كـ artifact `17389214794`، SHA-256 `cf6a8e48e6e3148437276c86e5fd7e429025478e7b24a0140fed012cf874500a`. يلزم تثبيته في المستودع ثم إعادة CI.

### المهمة 6 — معالجة فجوات الاحتفاظ بالبيانات وحدود الرفع

- **التاريخ:** 20 ديسمبر 2026
- **الحالة:** committed؛ ينتظر CI.
- **Commit الكود:** `fdf543cdf6379c19f41b9fb07d7190e49c3dd8c9`.
- **Commit CI/lockfile:** `c948ab377cdfc978376174627e37f9e434887086`.
- **login_attempts:** أضيف حذف دوري محدود الدفعة (500 سجل لكل محاولة دخول) لما تجاوز 30 يومًا، مع index على IP؛ السبب: الجدول كان يحتفظ بمحاولات الدخول بلا حد زمني، ما يسبب نموًا غير محدود ويطيل استعلامات throttling.
- **رفع الملفات:** أضيف ASGI middleware يحدد جسم طلب المرفقات بـ26MB والصور بـ6MB، ويحسب البايتات الفعلية حتى مع chunked requests قبل أن يقوم Starlette بعمل spool للملف؛ السبب: فحص 25MB داخل route كان يحدث بعد تحليل multipart، فلا يمنع تضخم التخزين المؤقت قبل الرفض.
- **الاختبارات:** 4 اختبارات لحدود الطلب، واختبار retention batch، وفهرس IP عبر migration `0016_login_attempt_ip_index`.
- **CI:** أضيفت وظيفة `lockfile-sync` لتحديث package-lock على فرع العمل ثم تمرير SHA الناتج إلى Windows build؛ هذا يمنع اختلاف package.json/package-lock ويضمن أن Windows يبني من lockfile المعتمد.
- **النتيجة:** لم تصدر بعد؛ تشغيل جديد بدأ على الفرع.

### المهمة 7 — مزامنة اختبارات PostgreSQL مع migration 0016

- **التاريخ:** 20 ديسمبر 2026
- **الحالة:** مكتملة كتعديل؛ ينتظر CI.
- **Commit:** `b46cb280f3dfb85ec22c69b719ca39874a2ae0b4`.
- **الملفات:** `scripts/check-postgres-acceptance.py` و`scripts/check-postgres-backup-restore.py`.
- **التغيير:** تحديث revision المتوقع من `0015_restrict_anesthesia_visit` إلى `0016_login_attempt_ip_index`.
- **السبب:** إضافة migration 0016 لفهرس login_attempts كانت ستجعل بوابتي PostgreSQL والنسخ الاحتياطي ترفضان قاعدة البيانات الجديدة بسبب توقع رأس migration القديم.

### المهمة 8 — إصلاح مزامنة lockfile مع تغييرات الفرع المتزامنة

- **التاريخ:** 20 ديسمبر 2026
- **الحالة:** إصلاح التزامن مكتمل، وlockfile تم اعتماده في المستودع؛ اختبار Windows الكامل لم يكتمل بعد.
- **Run أول:** [#50685800632](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50685800632) فشل lockfile-sync بسبب non-fast-forward عندما تقدم الفرع أثناء التشغيل.
- **الإصلاح:** أضيف `git fetch` ثم `git rebase origin/$GITHUB_REF_NAME` قبل الدفع في Workflow.
- **Run تالٍ:** #50685910304 نجح في وظيفة lockfile-sync ثم أُلغي بسبب تحديث Workflow جديد قبل اكتمال بقية الوظائف.
- **Lockfile commit:** `1369a6f7ae00a4171ba0200c1b69289289d8b6ab`؛ حدّث `apps/desktop/package-lock.json` إلى Vite 6.4.6.
- **Workflow fix commit:** `32c87d1370651b415a329bc96247e22f7967ba3c`.
- **السبب:** ضمان تحديث lockfile دون force-push أو فقد commits، وتجهيز Windows build لاستخدام نفس lockfile المحدث.
- **الاختبار المتبقي:** تشغيل كامل جديد يصل إلى Windows NSIS وfirst-run على SHA يتضمن lockfile.

### المهمة 9 — إصلاح تعارض إنشاء فهرس migration 0016

- **التاريخ:** 20 ديسمبر 2026
- **الحالة:** إصلاح committed؛ ينتظر إعادة الاختبار.
- **Run:** [#50685990678](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50685990678) بدأ على SHA `32c87d1...`.
- **النتائج المؤكدة:** Frontend + npm audit + pip-audit نجحت؛ Windows Server 2025 protection نجحت؛ lockfile-sync نجح.
- **الفشل:** PostgreSQL concurrency كشف `DuplicateTable: relation ix_login_attempts_ip_address already exists` لأن `Base.metadata.create_all` في مسار الاختبار أنشأ الفهرس قبل تشغيل Alembic migration 0016.
- **الإصلاح:** جعلت migration تتحقق من وجود الفهرس عبر SQLAlchemy Inspector قبل الإنشاء، وكذلك قبل الحذف في downgrade.
- **Commit:** `6c9c796be9d05867d0330a8fc4ba70c1cbd32601`.
- **السبب:** جعل migration آمنة سواء كان الفهرس موجودًا من metadata bootstrap أو لم يكن موجودًا في قاعدة إنتاجية ترقّى من 0015.
- **الاختبارات الأخرى:** أُلغيت/لم تكتمل بعد دفع الإصلاح؛ يلزم تشغيل جديد كامل.

### المهمة 10 — إعادة التحقق بعد إصلاح migration 0016

- **التاريخ:** 20 ديسمبر 2026
- **Run:** [#50686135217](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50686135217)
- **SHA الحدث:** `c052c5523b164cdd4cf66bc48370bc8e8367b80d`؛ وظيفة Windows تستخدم SHA الناتج من lockfile-sync.
- **الحالة الحالية:** جميع الوظائف غير الميدانية عدا Windows 2022 نجحت؛ Windows 2022 قيد التنفيذ.

| الاختبار | النتيجة |
|---|---|
| Backend Python 3.12 | 231/231 نجاح |
| Backend Python 3.14 | 231/231 نجاح |
| Deprecation/PendingDeprecation warnings as errors | لا تحذيرات توقف الاختبارات |
| Frontend build + npm audit | نجاح |
| pip-audit | نجاح |
| SQLite migrations | نجاح حتى head |
| PostgreSQL 17 migrations | نجاح حتى `0016_login_attempt_ip_index` |
| PostgreSQL runtime role | SELECT/INSERT/UPDATE/DELETE مسموحة؛ CREATE TABLE وALTER TABLE مرفوضة كما ينبغي |
| PostgreSQL concurrency | نجاح |
| PostgreSQL encrypted backup/restore | نجاح؛ استعادة بيانات المالك/المريض/التاريخ الطبي والزيارة المحذوفة والمرفقات byte-for-byte، والتحقق من Audit hash chain |
| Windows Server 2025 PostgreSQL protection | نجاح |
| Windows Server 2022 NSIS installer build | نجاح |
| Windows Server 2022 install/launch/UI smoke/uninstall | نجاح |
| Windows Server 2022 clean first-run PostgreSQL/API/TLS provisioning | نجاح |
| Final V1 automated acceptance gate | نجاح |

**الاستنتاج المرحلي:** جميع اختبارات الكود وقاعدة البيانات والاعتماديات أصبحت خضراء. لا يصدر اعتماد V1 الآلي النهائي حتى نجاح Windows installer/first-run والـGate التجميعي.

### المهمة 11 — بناء مثبت Windows NSIS

- **التاريخ:** 20 ديسمبر 2026
- **Run:** [#50686135217](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50686135217).
- **الحالة:** نجح بناء Frontend وNSIS Installer على Windows Server 2022.
- **المتبقي:** Smoke test للتثبيت والتشغيل والإزالة، ثم provisioning لأول تشغيل، ثم رفع artifact وmanifest.
- **السبب:** إثبات أن النسخة التي اجتازت الاختبارات البرمجية وقاعدة البيانات يمكن تحويلها إلى مثبت Windows قابل للتشغيل.

### المهمة 12 — اختبار المثبت على Windows

- **التاريخ:** 20 ديسمبر 2026
- **Run:** [#50686135217](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50686135217).
- **الحالة:** NSIS build نجح، واختبار التثبيت والتشغيل والإزالة نجح.
- **المتبقي:** clean first-run provisioning ورفع artifact.
- **السبب:** التحقق من أن المثبت ليس مجرد ملف يُبنى بنجاح، بل يُثبت ويشغّل ويُزال بصورة صحيحة على Windows.

### المهمة 13 — إكمال القبول الآلي وإصدار المثبت المرشح

- **التاريخ:** 20 ديسمبر 2026
- **Run:** [#50686135217](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50686135217) — **success، 11/11 jobs**.
- **SHA الحدث:** `c052c5523b164cdd4cf66bc48370bc8e8367b80d`.
- **SHA Windows packaging:** `6c784c5e0f9f255a6cb49dc1eb6208b8fa4f0364`.
- **النتيجة:** 231/231 Backend على Python 3.12 و231/231 على Python 3.14؛ Frontend وnpm audit وpip-audit؛ PostgreSQL 17 migrations/runtime role/concurrency/backup-restore؛ Windows Server 2025 protection؛ Windows Server 2022 NSIS build/install/launch/UI smoke/uninstall/first-run — كلها ناجحة.
- **Artifact:** `vet-med-v1-installer-15.zip`، ID `17391383719`، الحجم 2,074,366 bytes.
- **Installer:** `Vet med_0.4.21_x64-setup.exe`، الحجم 2,092,441 bytes، SHA-256 `959647E2FEC7FFC14357DFEB1A8DD2EEC84759FB498920F47452F5494A496C72`.
- **Manifest SHA-256:** `2d8c099e13a9fdb63b7fb31c85992a7672d1a8e432cca13c5b8ab9fdbfd68386`.
- **التوقيع:** غير مفعّل؛ المثبت غير موقّع Authenticode.
- **السبب:** إغلاق بوابات الكود والاعتماديات وقاعدة البيانات والتثبيت وأول تشغيل على Windows، وإنتاج ملف مرشح قابل للتحقق ببصمته.
- **حدود النتيجة:** هذا يثبت القبول الآلي على GitHub-hosted runners فقط؛ لا يثبت LAN العيادة الفعلية أو الاستعادة من USB خارجي أو الطابعة أو قبول الطبيب.

### المهمة 14 — فتح Pull Request للمراجعة دون دمج

- **التاريخ:** 20 ديسمبر 2026
- **PR:** [#40 — V1 readiness audit: security hardening and automated acceptance](https://github.com/veterinarydev-png/Ved_Med/pull/40).
- **الحالة:** مفتوح، mergeable، غير مدمج.
- **Base:** `main` عند `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8`.
- **Head:** `audit/v1-readiness-2026-12-20`؛ راجع PR #40 لمعرفة SHA الحالي.
- **المحتوى:** تغييرات الكود والتوثيق مجمعة في 22 ملفًا؛ أرقام commits الحالية ظاهرة مباشرة في PR #40.
- **السبب:** إبقاء تغييرات V1 معزولة وقابلة للمراجعة، مع الحفاظ على main دون تعديل قبل الموافقة. لم يتم الدمج.

### التحقق الأخير من PR head — 21 ديسمبر 2026

- آخر SHA للـPR عند التحقق: `6c9c796be9d05867d0330a8fc4ba70c1cbd32601`.
- Run #50688119398 نفّذ 11/11 jobs على نفس الـSHA وانتهى success.
- 231/231 Backend على Python 3.12 و231/231 على Python 3.14.
- Artifact الأحدث: `vet-med-v1-installer-15.zip`، ID `17391383719`، ZIP digest `4722ed6541d86d05d9a80589533f36edfa129d78c6cba28f6d4f5bf3a32352a9`.
- المثبت داخل الحزمة: 2,092,441 bytes؛ SHA-256 `959647E2FEC7FFC14357DFEB1A8DD2EEC84759FB498920F47452F5494A496C72`.
- Manifest SHA-256 `2d8c099e13a9fdb63b7fb31c85992a7672d1a8e432cca13c5b8ab9fdbfd68386`.
- التشغيل الأخير يعيد إثبات نفس النتائج على PR head الأحدث بعد تحديث وثائق المراجعة.

## 4. بوابات القبول المتبقية

### برمجية / آلية
- [ ] Backend pytest كامل مع deprecation warnings treated as errors.
- [ ] Python compileall.
- [ ] release version consistency.
- [ ] Frontend npm ci + TypeScript typecheck + Vite build.
- [ ] PostgreSQL 17 migrations والقيود append-only.
- [ ] PostgreSQL 17 concurrency: FEFO، تسويات المورد، دفعات الفواتير.
- [ ] PostgreSQL encrypted backup/restore مع المرفقات والتحقق من سلامة البيانات.
- [ ] PowerShell parser على جميع سكربتات النشر والقبول.
- [ ] Windows NSIS build/install/launch/uninstall.
- [ ] Windows first-run provisioning وإعداد PostgreSQL 17 والخدمة وTLS.
- [ ] فحص SHA الخاص بالمثبت وملف manifest.
- [ ] فحص أمني واعتماديات وأسرار.
- [ ] نجاح كل الوظائف على SHA واحد مطابق للفرع المرشح.

### ميدانية
- [ ] Windows 10/11 على أجهزة فعلية أو بيئات نظيفة ممثلة.
- [ ] إعادة تشغيل Windows بالكامل والتحقق من عودة PostgreSQL وAPI.
- [ ] جهاز خادم وجهازا عميل منفصلان على LAN فعلية.
- [ ] انقطاع الشبكة وعودتها وإعادة تشغيل العميل والخادم.
- [ ] نسخة احتياطية إلى وسيط منفصل ثم استعادة إلى وجهة مستقلة.
- [ ] مقارنة المرضى والزيارات والمرفقات وسلسلة Audit والأرصدة المالية والمخزون بعد الاستعادة.
- [ ] تجربة الطباعة وPDF والأجهزة الطرفية.
- [ ] اعتماد الطبيب ومسؤول العيادة لسير العمل والخصوصية والاحتفاظ بالبيانات.

## 5. قاعدة القرار

لا تستخدم بيانات مرضى حقيقية ولا تستبدل النظام القديم قبل اكتمال اختبارات الكود وCI والميدان، ومراجعة مسؤول العيادة. نجاح GitHub Actions لا يثبت أن شبكة العيادة أو الطابعة أو وسيط النسخ الاحتياطي قد اختُبر فعليًا.

## 6. سجل التغييرات اللاحقة

| التاريخ | المهمة | الملفات/الـSHA | النتيجة |
|---|---|---|---|
| 20-12-2026 | بدء المراجعة وتثبيت خط الأساس | `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8` | اكتشاف عطل uvloop وفجوة CI وتقادم توثيق |
| 20-12-2026 | إصلاح اعتماد Uvicorn على Windows وإضافة regression test | `9fa3fe8820d013c69a3fb49100a2f02691357021` | تعديل الكود والاختبار committed؛ التحقق قيد التشغيل |
| 20-12-2026 | إضافة Workflow قبول V1 للمستودع الأساسي | `e92447ee...` ثم `4b5a3cab...` | Run #50684743915 فشل؛ PostgreSQL والـ Windows2025 نجحت، وبقية العوائق موثقة أعلاه |
| 20-12-2026 | تحليل سجلات أول CI | `50684743915` | 223 اختبارًا ناجحًا واختبار قديم واحد فشل؛ كشف ثغرات اعتماديات وتحذير Python 3.14 |
| 20-12-2026 | CI بعد الإصلاحات | `50685158988` | 226/226 على Python 3.12 و3.14، dependency audits وPostgreSQL نجحت؛ Windows build فشل بسبب lockfile غير محدث |
| 20-12-2026 | حدود الرفع واحتفاظ login attempts وmigration 0016 | `fdf543cdf6379c19f41b9fb07d7190e49c3dd8c9` | الكود والاختبارات committed؛ CI قيد التنفيذ |
| 20-12-2026 | lockfile-sync لربط Windows build بالـ SHA المحدث | `c948ab377cdfc978376174627e37f9e434887086` | Workflow محدث؛ التشغيل الجديد قيد التنفيذ |
| 20-12-2026 | تحديث PostgreSQL acceptance/restore إلى migration 0016 | `b46cb280f3dfb85ec22c69b719ca39874a2ae0b4` | التوثيق والسكربتات متزامنة؛ CI ينتظر |
| 20-12-2026 | إصلاحات CI: dependencies + Python 3.14 + اختبار Workflow | `d20e04e16f65d96b2c988fbb8f520a6f9a62b8f3` | 226/226 Python 3.12 و3.14؛ audits وPostgreSQL نجحت؛ Windows build منعته lockfile stale |
