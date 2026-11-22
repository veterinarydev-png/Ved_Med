import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { ClinicProfile } from './types';

type EditableProfile = Omit<ClinicProfile, 'local_first' | 'currency_locked'>;
const emptyProfile: EditableProfile = {name:'Vet med Veterinary Clinic', phone:'', email:'', address:'', license_number:'', currency:'EGP'};

export default function ClinicSettingsPage({onSaved}: {onSaved:(profile:ClinicProfile)=>void}) {
  const [profile,setProfile] = useState<EditableProfile>(emptyProfile);
  const [loading,setLoading] = useState(true);
  const [currencyLocked,setCurrencyLocked] = useState(false);
  const [saving,setSaving] = useState(false);
  const [error,setError] = useState('');
  const [message,setMessage] = useState('');
  useEffect(() => {
    let active = true;
    api.clinic().then(value => { if(active) { setProfile({name:value.name,phone:value.phone || '',email:value.email || '',address:value.address || '',license_number:value.license_number || '',currency:value.currency || 'EGP'}); setCurrencyLocked(value.currency_locked); } })
      .catch(e => { if(active) setError((e as Error).message); })
      .finally(() => { if(active) setLoading(false); });
    return () => { active = false; };
  }, []);
  function update<K extends keyof EditableProfile>(key:K,value:EditableProfile[K]) { setProfile(current => ({...current,[key]:value})); }
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault(); setSaving(true); setError(''); setMessage('');
    try { const result = await api.updateClinic(profile); setProfile({name:result.name,phone:result.phone || '',email:result.email || '',address:result.address || '',license_number:result.license_number || '',currency:result.currency}); setCurrencyLocked(result.currency_locked); onSaved(result); setMessage('تم حفظ بيانات العيادة وتسجيل التغييرات في سجل التدقيق.'); }
    catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }
  if(loading) return <section className="panel"><p className="muted">جاري تحميل بيانات العيادة…</p></section>;
  return <section className="panel clinic-settings-panel">
    <div className="panel-heading"><div><h2>هوية العيادة</h2><p className="muted">تُستخدم هذه البيانات في رأس التقارير الطبية والإيصالات. التغيير مسجل باسم المستخدم ووقته.</p></div></div>
    {error && <div className="notice error" role="alert">{error}</div>}
    <form className="form-stack clinic-settings-form" onSubmit={submit}>
      <label>اسم العيادة<input required minLength={2} maxLength={180} value={profile.name} onChange={e=>update('name',e.target.value)}/></label>
      <div className="form-row"><label>رقم الهاتف<input maxLength={40} value={profile.phone} onChange={e=>update('phone',e.target.value)} placeholder="+20…"/></label><label>البريد الإلكتروني<input type="email" maxLength={160} value={profile.email || ''} onChange={e=>update('email',e.target.value)}/></label></div>
      <label>العنوان<textarea rows={3} maxLength={2000} value={profile.address || ''} onChange={e=>update('address',e.target.value)}/></label>
      <div className="form-row"><label>رقم الترخيص<input maxLength={100} value={profile.license_number || ''} onChange={e=>update('license_number',e.target.value)}/></label><label>العملة<select disabled={currencyLocked} value={profile.currency} onChange={e=>update('currency',e.target.value)}><option value="EGP">EGP — جنيه مصري</option><option value="SAR">SAR — ريال سعودي</option><option value="USD">USD — دولار أمريكي</option><option value="EUR">EUR — يورو</option><option value="GBP">GBP — جنيه إسترليني</option></select></label></div>
      {currencyLocked && <div className="notice warning">تم قفل العملة لأن النظام يحتوي على فواتير. هذا يمنع تغيير معنى المبالغ التاريخية؛ تغيير العملة يتطلب ترحيلًا ماليًا منضبطًا خارج إعدادات العيادة.</div>}
      <div className="clinic-settings-footer"><small className="muted">التعديلات لا تغيّر سجلات الفواتير السابقة أو المبالغ المحفوظة.</small><button className="primary" disabled={saving}>{saving?'جارٍ الحفظ…':'حفظ بيانات العيادة'}</button></div>
    </form>
    {message && <div className="inline-success">{message}</div>}
  </section>;
}
