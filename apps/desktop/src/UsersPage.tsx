import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type { StaffUser } from './types';
import { api } from './api';

const moduleLabels: Record<string,string> = {
  owners: 'أصحاب الحيوانات', pets: 'ملفات الحيوانات', medical_history: 'التاريخ المرضي',
  visits: 'الزيارات', vitals: 'العلامات الحيوية', diagnoses: 'التشخيصات',
  prescriptions: 'الوصفات العلاجية', vaccinations: 'التطعيمات', diagnostics: 'الفحوصات',
  procedures: 'الإجراءات والعمليات', hospitalization: 'الإقامة بالمستشفى', followups: 'المتابعة',
  attachments: 'المرفقات', finance: 'المالية', users: 'المستخدمون', permissions: 'الصلاحيات',
  audit: 'سجل التدقيق', backups: 'النسخ الاحتياطي', reports: 'التقارير', clinic: 'بيانات العيادة',
};
const actionLabels: Record<string,string> = {view:'عرض',create:'إضافة',edit:'تعديل',delete:'حذف',export:'تصدير',print:'طباعة',manage:'إدارة'};

export default function UsersPage({ isAdmin = false, isPrimaryAdmin = false, canViewPermissions = false }: { isAdmin?: boolean; isPrimaryAdmin?: boolean; canViewPermissions?: boolean }) {
  const [users, setUsers] = useState<StaffUser[]>([]);
  const [photoUrls, setPhotoUrls] = useState<Record<number, string>>({});
  const [photoBusy, setPhotoBusy] = useState(false);
  const [catalog, setCatalog] = useState<string[]>([]);
  const [selected, setSelected] = useState<StaffUser | null>(null);
  const [values, setValues] = useState<Record<string,boolean>>({});
  const [original, setOriginal] = useState<Record<string,boolean>>({});
  const [creating, setCreating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const selectionRequest = useRef(0);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [newUser, setNewUser] = useState({username:'',full_name:'',password:'',is_admin:false,staff_role:'reception' as 'doctor'|'reception'});
  useEffect(() => {
    if (!creating) return;
    const handleKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape' && !saving) setCreating(false); };
    window.addEventListener('keydown',handleKeyDown);
    return () => window.removeEventListener('keydown',handleKeyDown);
  },[creating,saving]);

  async function load() {
    setLoading(true);
    setError('');
    try {
      const u = await api.users();
      setUsers(u);
      if (canViewPermissions) {
        const c = await api.permissionCatalog();
        setCatalog(c.permission_keys);
      } else {
        setCatalog([]);
      }
    } catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  }
  useEffect(() => { void load(); }, [canViewPermissions]);

  useEffect(() => {
    let cancelled = false;
    const createdUrls: string[] = [];
    async function loadPhotos() {
      const entries = await Promise.all(users.filter(item => item.photo_available).map(async item => {
        try {
          const blob = await api.userPhoto(item.id);
          const url = URL.createObjectURL(blob);
          if (cancelled) { URL.revokeObjectURL(url); return null; }
          createdUrls.push(url);
          return [item.id, url] as const;
        } catch {
          return null;
        }
      }));
      if (!cancelled) {
        const next: Record<number, string> = {};
        for (const entry of entries) if (entry) next[entry[0]] = entry[1];
        setPhotoUrls(next);
      }
    }
    setPhotoUrls({});
    void loadPhotos();
    return () => {
      cancelled = true;
      for (const url of createdUrls) URL.revokeObjectURL(url);
    };
  }, [users]);

  async function choose(user: StaffUser) {
    const requestId = ++selectionRequest.current;
    setSelected(user); setMessage(''); setError('');
    if (!canViewPermissions) {
      setValues({}); setOriginal({});
      return;
    }
    setValues({}); setOriginal({});
    try {
      const result = await api.userPermissions(user.id);
      if (selectionRequest.current === requestId) { setValues(result.permissions); setOriginal(result.permissions); }
    } catch (e) {
      if (selectionRequest.current === requestId) setError((e as Error).message);
    }
  }

  const groups = useMemo(() => {
    const result: Record<string,string[]> = {};
    for (const key of catalog) { const [module] = key.split('.'); (result[module] ||= []).push(key); }
    return result;
  }, [catalog]);
  const changed = useMemo(() => catalog.filter(k => values[k] !== original[k]), [catalog, values, original]);

  async function save() {
    if (!selected || selected.is_admin || !changed.length) return;
    setSaving(true); setError(''); setMessage('');
    try {
      await api.setUserPermissions(selected.id, changed.map(permission_key => ({permission_key, allowed: !!values[permission_key]})));
      setOriginal({...values}); setMessage('تم حفظ الصلاحيات وتسجيل التغيير في سجل التدقيق.');
    } catch (e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  async function create(event: FormEvent) {
    event.preventDefault(); setSaving(true); setError('');
    try {
      const created = await api.createUser(newUser);
      setCreating(false); setNewUser({username:'',full_name:'',password:'',is_admin:false,staff_role:'reception'}); await load(); await choose(created);
      setMessage(newUser.is_admin ? 'تم إنشاء حساب المدير. سيُطلب منه تغيير كلمة المرور عند أول دخول.' : 'تم إنشاء حساب الموظف. سيُطلب منه تغيير كلمة المرور عند أول دخول.');
    } catch (e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  async function uploadPhoto(file?: File) {
    if (!selected || !file || !isAdmin) return;
    setPhotoBusy(true); setError(''); setMessage('');
    try {
      await api.uploadUserPhoto(selected.id, file);
      const refreshed = await api.users();
      setUsers(refreshed);
      const updated = refreshed.find(row => row.id === selected.id) || { ...selected, photo_available: true };
      setSelected(updated);
      setMessage('تم تحديث صورة حساب المستخدم.');
    } catch (e) { setError((e as Error).message); }
    finally { setPhotoBusy(false); }
  }

  async function removePhoto() {
    if (!selected || !isAdmin || !selected.photo_available) return;
    setPhotoBusy(true); setError(''); setMessage('');
    try {
      await api.deleteUserPhoto(selected.id);
      const refreshed = await api.users();
      setUsers(refreshed);
      const updated = refreshed.find(row => row.id === selected.id) || { ...selected, photo_available: false };
      setSelected(updated);
      setMessage('تم حذف صورة الحساب.');
    } catch (e) { setError((e as Error).message); }
    finally { setPhotoBusy(false); }
  }

  async function resetPassword() {
    if (!selected || selected.is_primary_admin || (selected.is_admin && !isPrimaryAdmin)) return;
    const password = window.prompt('أدخل كلمة مرور مؤقتة جديدة (12 حرفًا على الأقل):');
    if (!password) return;
    if (password.length < 12) { setError('كلمة المرور يجب ألا تقل عن 12 حرفًا.'); return; }
    setSaving(true);
    try { await api.resetUserPassword(selected.id, password); setMessage('تم تعيين كلمة مرور مؤقتة. سيُطلب من المستخدم تغييرها عند أول دخول، وأُلغيت جلساته القديمة.'); }
    catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  async function disableSelected() {
    if (!selected || selected.is_primary_admin || (selected.is_admin && !isPrimaryAdmin) || !window.confirm(`تعطيل حساب ${selected.full_name}؟ سيتم إنهاء جلساته الحالية.`)) return;
    setSaving(true);
    try { await api.disableUser(selected.id); await load(); setSelected(null); setValues({}); setMessage('تم تعطيل الحساب وإلغاء جلساته.'); }
    catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  return <div className="users-layout">
    <section className="panel staff-panel">
      <div className="panel-heading"><div><h2>حسابات الفريق</h2><p className="muted">إدارة الحسابات وحالة الدخول.</p></div><div className="heading-actions"><button type="button" className="secondary" onClick={() => void load()} disabled={loading}>{loading ? 'جارٍ التحميل…' : 'تحديث ↻'}</button>{isAdmin && <button type="button" className="primary" onClick={() => setCreating(true)}>＋ مستخدم</button>}</div></div>
      {loading ? <div className="timeline-loading"><span className="loading-spinner"/> جاري تحميل حسابات الفريق…</div> : users.length ? users.map(u => <button key={u.id} type="button" className={`staff-row ${selected?.id === u.id ? 'selected' : ''}`} onClick={() => void choose(u)}><span className="avatar pale staff-avatar">{photoUrls[u.id] ? <img src={photoUrls[u.id]} alt={`صورة ${u.full_name}`}/> : u.full_name.slice(0,1)}</span><span className="staff-name"><b>{u.full_name}</b><small>{u.username} · {u.is_primary_admin ? 'المدير الرئيسي' : u.is_admin ? 'مدير' : 'موظف'}</small></span><span className={!u.is_active ? 'inactive-pill' : u.must_change_password ? 'inactive-pill' : 'active-pill'}>{!u.is_active ? 'معطل' : u.must_change_password ? 'تغيير كلمة المرور مطلوب' : 'نشط'}</span></button>) : <div className="empty-state compact"><p>لا توجد حسابات مستخدمين.</p></div>}
    </section>
    <section className="panel permission-panel">
      {!selected ? <div className="empty-state"><div className="empty-icon">♙</div><h3>اختر مستخدمًا</h3><p>ستظهر صلاحياته الفردية هنا.</p></div> : <>
        <div className="panel-heading staff-detail-heading"><div className="staff-detail-identity"><span className="avatar staff-detail-avatar">{photoUrls[selected.id] ? <img src={photoUrls[selected.id]} alt={`صورة ${selected.full_name}`}/> : selected.full_name.slice(0,1)}</span><div><p className="eyebrow">INDIVIDUAL ACCESS CONTROL</p><h2>{selected.full_name}</h2><p className="muted">{selected.username} · {selected.is_primary_admin ? 'المدير الرئيسي' : selected.is_admin ? 'مدير نظام' : 'موظف'}</p></div></div><div className="heading-actions">{isAdmin && <><label className="photo-picker">{photoBusy ? 'جارٍ التحديث…' : 'تغيير الصورة'}<input type="file" accept="image/jpeg,image/png,image/webp" disabled={photoBusy} onChange={e => { const file=e.currentTarget.files?.[0]; void uploadPhoto(file); e.currentTarget.value=''; }}/></label>{selected.photo_available && <button type="button" className="danger-outline" onClick={removePhoto} disabled={photoBusy}>حذف الصورة</button>}</>}{isAdmin && !selected.is_primary_admin && (!selected.is_admin || isPrimaryAdmin) && <><button type="button" className="secondary" onClick={resetPassword} disabled={saving}>إعادة تعيين كلمة المرور</button><button type="button" className="danger-outline" onClick={disableSelected} disabled={saving}>تعطيل الحساب</button></>}</div></div>
        {selected.is_primary_admin ? <div className="notice">هذا هو حساب المدير الرئيسي. لا يمكن تعطيله أو إعادة تعيين كلمة مروره من حساب آخر.</div> : selected.is_admin ? <div className="notice">حساب المدير يمتلك جميع الصلاحيات تلقائيًا. إنشاء مدراء آخرين وإدارة حساباتهم متاحان للمدير الرئيسي فقط.</div> : <>
          {!isAdmin && !canViewPermissions && <div className="notice">يمكنك عرض قائمة الحسابات، لكن ليس لديك صلاحية عرض تفاصيل صلاحياتها.</div>}
          {!isAdmin && canViewPermissions && <div className="notice">عرض فقط: تعديل الحسابات والصلاحيات متاح لمدير النظام.</div>}
          {canViewPermissions && <><div className="permission-toolbar"><span>الصلاحيات مستقلة لكل قسم ولكل عملية.</span><span>{changed.length} تغييرات غير محفوظة</span></div>
          <div className="permission-groups">{Object.entries(groups).map(([module, keys]) => <div className="permission-group" key={module}><h3>{moduleLabels[module] || module}</h3><div className="permission-switches">{keys.map(key => { const action = key.split('.')[1]; return <label className="permission-switch" key={key}><span>{actionLabels[action] || action}</span><input type="checkbox" disabled={!isAdmin} checked={!!values[key]} onChange={e => setValues(v => ({...v,[key]:e.target.checked}))}/><i /></label>; })}</div></div>)}</div>
          <div className="permission-footer"><span className="muted">التغيير يطبق من جهة الخادم، وليس من الواجهة فقط.</span>{isAdmin && <button type="button" className="primary" onClick={save} disabled={saving || changed.length===0}>{saving ? 'جارٍ الحفظ…' : 'حفظ الصلاحيات'}</button>}</div></>}
        </>}
      </>}
    </section>
    {creating && <div className="modal-backdrop"><section className="modal" role="dialog" aria-modal="true" aria-label="إنشاء حساب جديد"><div className="modal-heading"><h2>إنشاء حساب جديد</h2><button type="button" onClick={() => setCreating(false)}>×</button></div><form className="form-stack" onSubmit={create}><label>الاسم الكامل<input required value={newUser.full_name} onChange={e=>setNewUser(v=>({...v,full_name:e.target.value}))}/></label><label>اسم المستخدم<input required minLength={3} value={newUser.username} onChange={e=>setNewUser(v=>({...v,username:e.target.value}))}/></label><label>كلمة مرور مؤقتة<input required minLength={12} type="password" value={newUser.password} onChange={e=>setNewUser(v=>({...v,password:e.target.value}))}/></label>{!newUser.is_admin && <label>وظيفة الموظف<select value={newUser.staff_role} onChange={e=>setNewUser(v=>({...v,staff_role:e.target.value as 'doctor'|'reception'}))}><option value="reception">موظف استقبال</option><option value="doctor">طبيب بيطري</option></select></label>}{isPrimaryAdmin && <label className="permission-switch"><span>إنشاء الحساب كمدير نظام</span><input type="checkbox" checked={newUser.is_admin} onChange={e=>setNewUser(v=>({...v,is_admin:e.target.checked}))}/><i /></label>}<p className="muted">سيُطلب من المستخدم تغيير كلمة المرور عند أول دخول. صلاحيات الاستقبال والطبيب تختلف تلقائيًا، ويمكن للمدير تعديلها بعد إنشاء الحساب.</p><button type="submit" className="primary full" disabled={saving}>إنشاء المستخدم</button></form></section></div>}
    {message && <div className="inline-success">{message}</div>}{error && <div className="notice error">{error}</div>}
  </div>;
}
