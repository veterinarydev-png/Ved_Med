import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { BackupEntry, BackupsSnapshot, BackupVerifyResult } from './types';

const emptySnapshot:BackupsSnapshot = {configured:false,storage_backend:'local',destination:null,directory_available:false,directory_writable:false,items:[]};

function formatBytes(value:number) {
  if (value < 1024) return `${value} بايت`;
  if (value < 1024*1024) return `${(value/1024).toFixed(1)} كيلوبايت`;
  if (value < 1024*1024*1024) return `${(value/1024/1024).toFixed(1)} ميجابايت`;
  return `${(value/1024/1024/1024).toFixed(2)} جيجابايت`;
}

export default function BackupPage({canCreate,canVerify}:{canCreate:boolean;canVerify:boolean}) {
  const [snapshot,setSnapshot] = useState<BackupsSnapshot>(emptySnapshot);
  const [loading,setLoading] = useState(true);
  const [creating,setCreating] = useState(false);
  const [verifying,setVerifying] = useState(false);
  const [downloading,setDownloading] = useState<string|null>(null);
  const [showCreate,setShowCreate] = useState(false);
  const [passphrase,setPassphrase] = useState('');
  const [confirmPassphrase,setConfirmPassphrase] = useState('');
  const [verifyTarget,setVerifyTarget] = useState<BackupEntry|null>(null);
  const [verifyPassphrase,setVerifyPassphrase] = useState('');
  const [verification,setVerification] = useState<BackupVerifyResult|null>(null);
  const [error,setError] = useState('');
  const [message,setMessage] = useState('');
  const remoteBackupStore = snapshot.storage_backend === 's3' || snapshot.storage_backend === 'supabase';
  const temporarySupabaseArchive = snapshot.storage_backend === 'supabase';

  async function load() {
    setLoading(true); setError('');
    try { setSnapshot(await api.backups()); }
    catch(e) { setError((e as Error).message); }
    finally { setLoading(false); }
  }
  useEffect(()=>{void load();},[]);

  async function create(event:FormEvent) {
    event.preventDefault(); setError(''); setMessage(''); setVerification(null);
    if(passphrase.length<16) {setError('كلمة مرور النسخة يجب ألا تقل عن 16 حرفًا.');return;}
    if(passphrase!==confirmPassphrase) {setError('تأكيد كلمة المرور غير مطابق.');return;}
    setCreating(true);
    try {
      const result=await api.createBackup(passphrase);
      setMessage(`تم إنشاء نسخة مشفرة بنجاح: ${result.filename} · ${formatBytes(result.size_bytes)}. احتفظ بكلمة المرور في مكان منفصل.`);
      setPassphrase(''); setConfirmPassphrase(''); setShowCreate(false);
      await load();
    } catch(e) {setError((e as Error).message);}
    finally {setCreating(false);}
  }

  async function downloadBackup(item:BackupEntry) {
    setError(''); setMessage(''); setDownloading(item.filename);
    try {
      const blob = await api.downloadBackup(item.filename);
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = objectUrl;
      anchor.download = item.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
      setMessage(`بدأ تنزيل النسخة المشفرة: ${item.filename}. احتفظ بها على وسيط آمن خارج جهاز الخادم.`);
    } catch(e) { setError((e as Error).message); }
    finally { setDownloading(null); }
  }

  async function verify(event:FormEvent) {
    event.preventDefault(); if(!verifyTarget) return;
    setError(''); setMessage(''); setVerification(null); setVerifying(true);
    try {
      const result=await api.verifyBackup(verifyTarget.filename,verifyPassphrase);
      setVerification(result);
      setMessage(`النسخة سليمة. تاريخ الإنشاء: ${new Date(result.created_at).toLocaleString('ar-EG')} · الملفات: ${result.file_count}.`);
      setVerifyTarget(null); setVerifyPassphrase('');
    } catch(e) {setError((e as Error).message);}
    finally {setVerifying(false);}
  }

  return <>
    {error && <div className="notice error" role="alert">{error}</div>}
    {message && <div className="inline-success" role="status">{message}</div>}
    <div className="page-heading">
      <div><p className="eyebrow">BACKUP & RECOVERY CONTROL</p><h1>النسخ الاحتياطي والاستعادة</h1><p className="muted">نسخ مشفرة لقاعدة البيانات ومرفقات المرضى، مع سجل تدقيق والتحقق من سلامة الملف.</p></div>
      <div className="heading-actions">
        <button type="button" className="secondary" onClick={()=>void load()} disabled={loading}>{loading?'جارٍ التحديث…':'تحديث ↻'}</button>
        {canCreate && <button type="button" className="primary" onClick={()=>{setShowCreate(!showCreate);setPassphrase('');setConfirmPassphrase('');setError('');setMessage('');}} disabled={!snapshot.directory_writable}>＋ إنشاء نسخة مشفرة</button>}
      </div>
    </div>

    <div className="stats-grid">
      <div className="stat-card"><span>النسخ المسجلة</span><strong>{snapshot.items.length}</strong><small>في وجهة النسخ المحددة على الخادم</small></div>
      <div className="stat-card"><span>وجهة النسخ</span><strong className={snapshot.directory_available?'online-text':'danger-text'}>{snapshot.directory_available?'متاحة':'غير متاحة'}</strong><small>{snapshot.configured?(temporarySupabaseArchive?'تم ضبط مخزن Supabase المؤقت على الخادم':remoteBackupStore?'تم ضبط مخزن R2 على الخادم':'تم ضبط مسار النسخ على الخادم'):(remoteBackupStore?'إعدادات مخزن النسخ السحابي غير مكتملة':'لم يتم ضبط VETMED_BACKUP_DIR')}</small></div>
      <div className="stat-card"><span>الصيغة</span><strong>VMBK02</strong><small>AES-256-GCM · Scrypt · SHA-256 manifest</small></div>
    </div>

    {!snapshot.configured && <div className="notice warning backup-config-notice">
      <b>إعداد وجهة النسخ مطلوب قبل الاستخدام</b>
      {remoteBackupStore ? <>
        {snapshot.backup_supported === false
          ? <p>خادم Cloud لا يحتوي أدوات PostgreSQL 17 المطلوبة للنسخ والاستعادة، أو أن موصل قاعدة البيانات غير جاهز.</p>
          : temporarySupabaseArchive ? <>
              <p>تُحفظ النسخ المشفرة مؤقتًا في Bucket خاص منفصل باسم <code>vetmed-backup-archives</code>، باستخدام بيانات اتصال Supabase الموجودة على الخادم فقط. كل نسخة تُقسّم إلى أجزاء 8 MiB وبحد مؤقت 512 MiB للنسخة و768 MiB إجماليًا.</p>
              <small className="muted">لا تحتاج إلى مفاتيح إضافية الآن. هذه وجهة انتقالية وليست أرشيفًا دائمًا؛ انقل النسخ إلى R2 وتحقق منها قبل تنظيف هذا الـBucket.</small>
            </> : <p>اضبط متغيرات S3-compatible على الخادم فقط، ولا تضع مفاتيح الوصول داخل Desktop أو GitHub.</p>}
        {!temporarySupabaseArchive && <><pre>VETMED_BACKUP_STORAGE_BACKEND=s3
VETMED_BACKUP_S3_ENDPOINT_URL=https://ACCOUNT_ID.r2.cloudflarestorage.com
VETMED_BACKUP_S3_BUCKET=your-private-bucket
VETMED_BACKUP_S3_ACCESS_KEY_ID=server-secret
VETMED_BACKUP_S3_SECRET_ACCESS_KEY=server-secret
VETMED_BACKUP_S3_REGION=auto
VETMED_BACKUP_S3_PREFIX=vetmed-backups</pre>
        <p>أنشئ Bucket خاصًا ومفتاحًا مقيّدًا به، ثم أعد تشغيل خدمة Vet med API.</p></>}
      </> : <>
        <p>على جهاز الخادم، وصّل قرصًا منفصلًا أو USB موثوقًا، ثم افتح PowerShell بصفة مسؤول وشغّل أداة الإعداد. تكتشف الأداة قرصًا منفصلًا مناسبًا تلقائيًا:</p>
        <pre>powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\ProgramData\VetMed\scripts\set-backup-destination.ps1" -AutoDetect</pre>
        <p>أو حدّد المسار بنفسك، مثل:</p>
        <pre>powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\ProgramData\VetMed\scripts\set-backup-destination.ps1" -Destination "E:\VetMedBackups"</pre>
        <p>الأداة تتحقق من أن الوجهة على قرص غير قرص Windows، وتمنح LocalService صلاحية الكتابة، وتحدّث إعداد الخادم ثم تعيد تشغيله. عند فصل USB ستتوقف النسخ بدل التحويل إلى قرص النظام.</p>
      </>}
    </div>}
    {snapshot.configured && !snapshot.directory_available && <div className="notice warning backup-config-notice">
      <b>وجهة النسخ غير متاحة</b>
      <p>{remoteBackupStore?'خادم التخزين البعيد غير متاح أو أن صلاحية قراءة/عرض الملفات غير مكتملة. تحقق من عنوان الخدمة وبيانات الوصول واسم الـBucket.':'المسار المحدد غير موجود أو غير قابل للقراءة. تحقق من توصيل القرص أو الـ USB وصلاحيات حساب خدمة الخادم. النظام لن يحوّل النسخ تلقائيًا إلى قرص النظام.'}</p>
      <small>{snapshot.destination}</small>
    </div>}
    {snapshot.directory_available && !snapshot.directory_writable && <div className="notice warning backup-config-notice"><b>وجهة النسخ للقراءة فقط</b><p>يمكن عرض الملفات والتحقق منها، لكن حساب خدمة الخادم لا يملك صلاحية الكتابة لإنشاء نسخة جديدة. راجع صلاحيات المجلد على الخادم.</p></div>}
    {snapshot.directory_available && <div className="panel backup-destination"><b>وجهة النسخ الحالية</b><code dir="ltr">{snapshot.destination}</code><small className="muted">{temporarySupabaseArchive?'مخزن انتقالي محدود: كل ملف 8 MiB كحد أقصى، وإجمالي الأرشيفات 768 MiB. انقل النسخ إلى R2 بعد تفعيله ثم تحقق منها قبل حذف هذا المخزن.':remoteBackupStore?'يتم رفع ملفات VMBK02 المشفرة إلى Bucket خاص على مزود التخزين السحابي باستخدام بيانات الخادم فقط.':'الخادم يكتب إلى هذا المسار فقط. تأكد أن الوجهة على وسيط منفصل وأن لديك نسخة إضافية خارج العيادة.'}</small></div>}

    {showCreate && canCreate && snapshot.directory_available && <section className="panel backup-create-panel">
      <div className="panel-heading"><div><h2>إنشاء نسخة احتياطية مشفرة</h2><p className="muted">يتم تضمين قاعدة البيانات ومجلد المرفقات في ملف واحد مشفر.</p></div><button type="button" className="text-button" onClick={()=>{setShowCreate(false);setPassphrase('');setConfirmPassphrase('');}} disabled={creating}>إغلاق</button></div>
      <form className="form-stack backup-form" onSubmit={create}>
        <label>كلمة مرور تشفير النسخة<input type="password" autoComplete="new-password" minLength={16} maxLength={256} required value={passphrase} onChange={e=>setPassphrase(e.target.value)} /></label>
        <label>تأكيد كلمة المرور<input type="password" autoComplete="new-password" minLength={16} maxLength={256} required value={confirmPassphrase} onChange={e=>setConfirmPassphrase(e.target.value)} /></label>
        <small className="muted">استخدم كلمة مرور طويلة وفريدة (16 حرفًا على الأقل). لا تُحفظ داخل البرنامج ولا يمكن استعادة النسخة بدونها. احتفظ بها خارج جهاز الخادم.</small>
        <button type="submit" className="primary full" disabled={creating}>{creating?'جارٍ إنشاء النسخة المشفرة…':'إنشاء والتحقق من ملف النسخة'}</button>
      </form>
    </section>}

    <section className="panel">
      <div className="panel-heading"><div><h2>ملفات النسخ الاحتياطي</h2><p className="muted">كل ملف يحتوي على Manifest للتحقق من أحجام الملفات وبصماتها.</p></div><span className="code-pill">{snapshot.items.length} ملف</span></div>
      {loading ? <div className="timeline-loading"><span className="loading-spinner"/> جاري قراءة قائمة النسخ…</div>
        : !snapshot.directory_available ? <div className="empty-state compact"><p>لا يمكن الوصول إلى ملفات النسخ حتى تُضبط الوجهة وتكون متصلة.</p></div>
        : snapshot.items.length===0 ? <div className="empty-state compact"><p>لا توجد نسخ احتياطية في الوجهة الحالية.</p></div>
        : <div className="table-wrap"><table><thead><tr><th>اسم الملف</th><th>تاريخ آخر تعديل</th><th>الحجم</th><th>الإجراءات</th></tr></thead><tbody>
          {snapshot.items.map(item=><tr key={item.filename}><td><b>{item.filename}</b><small className="block-sub">ملف مشفر · لا يحتوي على كلمة المرور</small></td><td>{new Date(item.modified_at).toLocaleString('ar-EG')}</td><td>{formatBytes(item.size_bytes)}</td><td className="table-actions">
            <button type="button" className="text-button" onClick={()=>void downloadBackup(item)} disabled={downloading!==null}>{downloading===item.filename?'جارٍ التنزيل…':'تنزيل النسخة'}</button>
            {canVerify?<button type="button" className="text-button" onClick={()=>{setVerifyTarget(item);setVerifyPassphrase('');setVerification(null);setError('');}} disabled={downloading!==null}>التحقق</button>:<span className="muted">لا توجد صلاحية تحقق</span>}
          </td></tr>)}
        </tbody></table></div>}
    </section>

    {verification && <section className="panel"><div className="panel-heading"><div><h2>نتيجة التحقق والفحص الأولي</h2><p className="muted">{verification.file_count} ملفًا داخل النسخة · {formatBytes(verification.size_bytes)}</p></div><span className="active-pill">الملف سليم</span></div><p className="muted">SHA-256</p><code className="backup-hash">{verification.sha256}</code>{verification.restore_preflight && <div className={verification.restore_preflight.ready ? 'inline-success' : 'notice warning'} style={{marginTop:12}}><b>{verification.restore_preflight.ready ? 'فحص ما قبل الاستعادة ناجح مبدئيًا' : 'الملف سليم لكن فحص الاستعادة لم يكتمل'}</b><p>{verification.restore_preflight.ready ? 'تم التحقق من قابلية قراءة تفريغ قاعدة البيانات ووجود مجلد المرفقات. هذا لا يستبدل تجربة استعادة فعلية.' : 'حالة الفحص: ' + verification.restore_preflight.status + '. يلزم توفر أدوات الاستعادة أو معالجة الملف قبل محاولة الاستعادة.'}</p><small>قاعدة البيانات: {verification.restore_preflight.database_check} · عناصر التخزين: {verification.restore_preflight.storage_file_count} ملف · {formatBytes(verification.restore_preflight.storage_size_bytes)}</small></div>}<small className="block-sub">هذا فحص غير تدميري للملف. لا يتصل بقاعدة بيانات العيادة الحية ولا يثبت نجاح استعادة فعلية على خادم الإنتاج.</small></section>}

    <section className="panel backup-restore-guidance">
      <div className="panel-heading"><div><h2>استعادة نسخة احتياطية</h2><p className="muted">إجراء صيانة Offline لتجنب استبدال قاعدة البيانات أثناء وجود اتصالات نشطة.</p></div><span className="status-pill">يتطلب إيقاف API</span></div>
      {remoteBackupStore ? <>
        <ol>
          <li>تحقق من سلامة النسخة أولًا، واحتفظ بنسخة مستقلة منها.</li>
          <li>أوقف خدمة Vet med API على Render قبل الاستعادة؛ لا تنفذها أثناء استقبال طلبات العيادة.</li>
          <li>من جهاز صيانة موثوق عليه PostgreSQL 17 وبيانات اتصال Supabase وR2، نفّذ الأمر التالي. الأداة تنزّل نسخة R2 وترفع نسخة الرجوع إلى R2 قبل تعديل البيانات.</li>
          <li>بعد نجاح الاستعادة، افحص قاعدة البيانات والمرفقات وسجل التدقيق، ثم أعد تشغيل خدمة API.</li>
        </ol>
        <pre>python -m app.backup_tool restore --file "VetMed_YYYYMMDD_HHMMSS_ffffff.vmbak" --from-archive --confirm-destructive</pre>
      </> : <>
        <ol>
          <li>تحقق من سلامة الملف من هذه الصفحة، واحتفظ بنسخة مستقلة من الحالة الحالية.</li>
          <li>أوقف مهمة Windows باسم <code>VetMed API</code> وتأكد أن المنفذ <code>8765</code> لا يستقبل اتصالات.</li>
          <li>من جهاز الخادم افتح PowerShell كمسؤول وشغّل أداة الاستعادة، مع استبدال المسار بمكان ملف النسخة:</li>
        </ol>
        <pre>powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\ProgramData\VetMed\scripts\restore-backup.ps1" -File "E:\VetMedBackups\VetMed_....vmbak" -ConfirmDestructive</pre>
        <ol start={4}>
          <li>اترك API متوقفًا حتى تفحص سجلات المرضى والمرفقات وسلسلة التدقيق. بعد التأكد أعد تشغيل مهمة <code>VetMed API</code>.</li>
        </ol>
      </>}
      <div className="notice warning">لا توجد استعادة مباشرة داخل الجلسة الحالية عمدًا. فشل الاستعادة أو فشل الرجوع التلقائي في PostgreSQL يتطلب بقاء الخادم متوقفًا ومراجعة مسؤول قاعدة البيانات.</div>
    </section>

    {verifyTarget && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!verifying){setVerifyTarget(null);setVerifyPassphrase('');}}}><section className="modal" role="dialog" aria-modal="true" aria-label="التحقق من نسخة احتياطية">
      <div className="modal-heading"><h2>التحقق من ملف النسخة</h2><button type="button" onClick={()=>{setVerifyTarget(null);setVerifyPassphrase('');}} disabled={verifying}>×</button></div>
      <p className="muted">{verifyTarget.filename}</p>
      <form className="form-stack" onSubmit={verify}>
        <label>كلمة مرور فك التحقق<input type="password" autoComplete="current-password" minLength={16} required autoFocus value={verifyPassphrase} onChange={e=>setVerifyPassphrase(e.target.value)}/></label>
        <small className="muted">لا يُعاد تحميل البيانات إلى قاعدة العيادة. يتم فكها في مجلد مؤقت وفحص الـ Manifest ثم حذف الملفات المؤقتة.</small>
        <button type="submit" className="primary full" disabled={verifying}>{verifying?'جارٍ التحقق…':'تحقق من الملف وفحص جاهزية الاستعادة'}</button>
      </form>
    </section></div>}
  </>;
}
