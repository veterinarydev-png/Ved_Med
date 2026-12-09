import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { BackupEntry, BackupsSnapshot, BackupVerifyResult } from './types';

const emptySnapshot:BackupsSnapshot = {configured:false,destination:null,directory_available:false,directory_writable:false,items:[]};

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
  const [showCreate,setShowCreate] = useState(false);
  const [passphrase,setPassphrase] = useState('');
  const [confirmPassphrase,setConfirmPassphrase] = useState('');
  const [verifyTarget,setVerifyTarget] = useState<BackupEntry|null>(null);
  const [verifyPassphrase,setVerifyPassphrase] = useState('');
  const [verification,setVerification] = useState<BackupVerifyResult|null>(null);
  useEffect(() => {
    if (!verifyTarget) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !verifying) {
        setVerifyTarget(null);
        setVerifyPassphrase('');
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [verifyTarget, verifying]);
  const [error,setError] = useState('');
  const [message,setMessage] = useState('');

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
      <div className="stat-card"><span>وجهة النسخ</span><strong className={snapshot.directory_available?'online-text':'danger-text'}>{snapshot.directory_available?'متاحة':'غير متاحة'}</strong><small>{snapshot.configured?'تم ضبط المسار في إعدادات الخادم':'لم يتم ضبط VETMED_BACKUP_DIR'}</small></div>
      <div className="stat-card"><span>الصيغة</span><strong>VMBK02</strong><small>AES-256-GCM · Scrypt · SHA-256 manifest</small></div>
    </div>

    {!snapshot.configured && <div className="notice warning backup-config-notice">
      <b>إعداد وجهة النسخ مطلوب قبل الاستخدام</b>
      <p>على جهاز الخادم الرئيسي، افتح PowerShell كمسؤول ووصل وحدة USB أو قرص NTFS منفصل. أداة الإعداد تتحقق من المساحة ونظام الملفات وصلاحيات حساب الخدمة، ثم تحدّث إعدادات API بأمان وتعيد تشغيله.</p>
      <pre>powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\ProgramData\VetMed\scripts\set-backup-destination.ps1" -AutoDetect</pre>
      <p>لاختيار مسار محدد بدل الاكتشاف التلقائي:</p>
      <pre>powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\ProgramData\VetMed\scripts\set-backup-destination.ps1" -Destination "E:\VetMedBackups"</pre>
      <p>القرص يجب أن يكون NTFS ومنفصلًا عن قرص Windows/بيانات العيادة، وبمساحة خالية لا تقل عن 2 جيجابايت. بعد ظهور رسالة نجاح، اضغط «تحديث» هنا.</p>
    </div>}
    {snapshot.configured && !snapshot.directory_available && <div className="notice warning backup-config-notice">
      <b>وجهة النسخ غير متاحة</b>
      <p>المسار المحدد غير موجود أو غير قابل للقراءة. تحقق من توصيل القرص أو الـ USB وصلاحيات حساب خدمة الخادم. النظام لن يحوّل النسخ تلقائيًا إلى قرص النظام.</p>
      <small>{snapshot.destination}</small>
    </div>}
    {snapshot.directory_available && !snapshot.directory_writable && <div className="notice warning backup-config-notice"><b>وجهة النسخ للقراءة فقط</b><p>يمكن عرض الملفات والتحقق منها، لكن حساب خدمة الخادم لا يملك صلاحية الكتابة لإنشاء نسخة جديدة. راجع صلاحيات المجلد على الخادم.</p></div>}
    {snapshot.directory_available && <div className="panel backup-destination"><b>وجهة النسخ الحالية</b><code dir="ltr">{snapshot.destination}</code><small className="muted">الخادم يكتب إلى هذا المسار فقط. تأكد أن الوجهة على وسيط منفصل وأن لديك نسخة إضافية خارج العيادة.</small></div>}

    {showCreate && canCreate && snapshot.directory_available && <section className="panel backup-create-panel">
      <div className="panel-heading"><div><h2>إنشاء نسخة احتياطية مشفرة</h2><p className="muted">يتم تضمين قاعدة البيانات ومجلد المرفقات في ملف واحد مشفر.</p></div><button type="button" className="text-button" onClick={()=>{setShowCreate(false);setPassphrase('');setConfirmPassphrase('');}} disabled={creating}>إغلاق</button></div>
      <form className="form-stack backup-form" onSubmit={create}>
        <label>كلمة مرور تشفير النسخة<input type="password" autoComplete="new-password" minLength={16} maxLength={256} required value={passphrase} onChange={e=>setPassphrase(e.target.value)} /></label>
        <label>تأكيد كلمة المرور<input type="password" autoComplete="new-password" minLength={16} maxLength={256} required value={confirmPassphrase} onChange={e=>setConfirmPassphrase(e.target.value)} /></label>
        <small className="muted">استخدم كلمة مرور طويلة وفريدة (16 حرفًا على الأقل). لا تُحفظ داخل البرنامج ولا يمكن استعادة النسخة بدونها. احتفظ بها خارج جهاز الخادم.</small>
        <button type="submit" className="primary full" disabled={creating}>{creating?'جارٍ إنشاء النسخة المشفرة…':'إنشاء نسخة مشفرة'}</button>
      </form>
    </section>}

    <section className="panel">
      <div className="panel-heading"><div><h2>ملفات النسخ الاحتياطي</h2><p className="muted">كل ملف يحتوي على Manifest للتحقق من أحجام الملفات وبصماتها.</p></div><span className="code-pill">{snapshot.items.length} ملف</span></div>
      {loading ? <div className="timeline-loading"><span className="loading-spinner"/> جاري قراءة قائمة النسخ…</div>
        : !snapshot.directory_available ? <div className="empty-state compact"><p>لا يمكن الوصول إلى ملفات النسخ حتى تُضبط الوجهة وتكون متصلة.</p></div>
        : snapshot.items.length===0 ? <div className="empty-state compact"><p>لا توجد نسخ احتياطية في الوجهة الحالية.</p></div>
        : <div className="table-wrap"><table><thead><tr><th>اسم الملف</th><th>تاريخ آخر تعديل</th><th>الحجم</th><th>سلامة الملف</th></tr></thead><tbody>
          {snapshot.items.map(item=><tr key={item.filename}><td><b>{item.filename}</b><small className="block-sub">ملف مشفر · لا يحتوي على كلمة المرور</small></td><td>{new Date(item.modified_at).toLocaleString('ar-EG')}</td><td>{formatBytes(item.size_bytes)}</td><td>{canVerify?<button type="button" className="text-button" onClick={()=>{setVerifyTarget(item);setVerifyPassphrase('');setVerification(null);setError('');}}>التحقق من النسخة</button>:<span className="muted">لا توجد صلاحية</span>}</td></tr>)}
        </tbody></table></div>}
    </section>

    {verification && <section className="panel"><div className="panel-heading"><div><h2>نتيجة آخر تحقق</h2><p className="muted">{verification.file_count} ملفًا داخل النسخة · {formatBytes(verification.size_bytes)}</p></div><span className="active-pill">التحقق ناجح</span></div><p className="muted">SHA-256</p><code className="backup-hash">{verification.sha256}</code><small className="block-sub">هذا يثبت سلامة الملف المشفر ومحتوياته وفق الـ Manifest، لكنه لا يثبت وحده نجاح استعادة قاعدة البيانات على خادم الإنتاج.</small></section>}

    <section className="panel backup-restore-guidance">
      <div className="panel-heading"><div><h2>استعادة نسخة احتياطية</h2><p className="muted">إجراء صيانة Offline لتجنب استبدال قاعدة البيانات أثناء وجود اتصالات نشطة.</p></div><span className="status-pill">يتطلب إيقاف API</span></div>
      <ol>
        <li>تحقق من سلامة الملف من هذه الصفحة، واحتفظ بنسخة من الحالة الحالية قبل الاستعادة.</li>
        <li>أوقف مهمة Windows باسم <code>VetMed API</code> وتأكد أن المنفذ <code>8765</code> لا يستقبل اتصالات.</li>
        <li>من جهاز الخادم، افتح PowerShell كمسؤول وشغّل أداة الاستعادة المثبتة مع مسار ملف النسخة والخيار <code>-ConfirmDestructive</code>:</li>
        <pre>powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\ProgramData\VetMed\scripts\restore-backup.ps1" -File "E:\VetMedBackups\VetMed_YYYYMMDD_HHMMSS_ffffff.vmbak" -ConfirmDestructive</pre>
        <li>اترك API متوقفًا حتى تفحص سجلات المرضى، المرفقات، وقيمة سلسلة التدقيق، ثم أعد تشغيل الخدمة.</li>
      </ol>
      <div className="notice warning">لا توجد استعادة مباشرة داخل الجلسة الحالية عمدًا. فشل الاستعادة أو فشل الرجوع التلقائي في PostgreSQL يتطلب بقاء الخادم متوقفًا ومراجعة مسؤول قاعدة البيانات.</div>
    </section>

    {verifyTarget && <div className="modal-backdrop"><section className="modal" role="dialog" aria-modal="true" aria-label="التحقق من نسخة احتياطية">
      <div className="modal-heading"><h2>التحقق من ملف النسخة</h2><button type="button" onClick={()=>{setVerifyTarget(null);setVerifyPassphrase('');}} disabled={verifying}>×</button></div>
      <p className="muted">{verifyTarget.filename}</p>
      <form className="form-stack" onSubmit={verify}>
        <label>كلمة مرور فك التحقق<input type="password" autoComplete="current-password" minLength={16} required autoFocus value={verifyPassphrase} onChange={e=>setVerifyPassphrase(e.target.value)}/></label>
        <small className="muted">لا يُعاد تحميل البيانات إلى قاعدة العيادة. يتم فكها في مجلد مؤقت وفحص الـ Manifest ثم حذف الملفات المؤقتة.</small>
        <button type="submit" className="primary full" disabled={verifying}>{verifying?'جارٍ التحقق…':'تحقق من التشفير والبصمات'}</button>
      </form>
    </section></div>}
  </>;
}
