import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { ClinicProfile } from './types';

type EditableProfile = Omit<ClinicProfile, 'local_first' | 'currency_locked'>;
const emptyProfile: EditableProfile = {name:'Vet med Veterinary Clinic', phone:'', email:'', address:'', license_number:'', currency:'EGP'};

export default function ClinicSettingsPage({onSaved}: {onSaved:(profile:ClinicProfile)=>void}) {
  const [profile,setProfile] = useState<EditableProfile>(emptyProfile);
  const [loading,setLoading] = useState(true);
  const [loaded,setLoaded] = useState(false);
  const [reloadKey,setReloadKey] = useState(0);
  const [saving,setSaving] = useState(false);
  const [loadError,setLoadError] = useState('');
  const [error,setError] = useState('');
  const [message,setMessage] = useState('');
  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError('');
    api.clinic().then(value => {
      if(active) {
        setProfile({name:value.name,phone:value.phone || '',email:value.email || '',address:value.address || '',license_number:value.license_number || '',currency:value.currency || 'EGP'});
        setLoaded(true);
      }
    })
      .catch(e => { if(active) setLoadError((e as Error).message || 'تعذر تحميل بيانات العيادة.'); })
      .finally(() => { if(active) setLoading(false); });
    return () => { active = false; };
  }, [reloadKey]);
  function update<K extends keyof EditableProfile>(key:K,value:EditableProfile[K]) { setProfile(current => ({...current,[key]:value})); }
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault(); setSaving(true); setError(''); setMessage('');
    try { const result = await api.updateClinic(profile); setProfile({name:result.name,phone:result.phone || '',email:result.email || '',address:result.address || '',license_number:result.license_number || '',currency:result.currency}); onSaved({...result,currency:"EGP"}); setMessage('تم حفظ بيانات العيادة وتسجيل التغييرات في سجل التدقيق.'); }
    catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }
  if(loading) return <section className="panel"><div className="timeline-loading" role="status"><span className="loading-spinner"/> جاري تحميل بيانات العيادة…</div></section>;
  if(!loaded) return <section className="panel clinic-settings-panel"><div className="panel-heading"><div><h2>هوية العيادة</h2><p className="muted">لم يتم تحميل الإعدادات الحالية، لذلك تم إيقاف نموذج التعديل لحماية البيانات من الاستبدال بالقيم الافتراضية.</p></div></div><div className="notice error" role="alert">{loadError || 'بيانات العيادة غير متاحة.'}</div><button type="button" className="secondary" onClick={() => setReloadKey(v=>v+1)}>إعادة محاولة التحميل ↻</button></section>;
  return <section className="panel clinic-settings-panel">
    <div className="panel-heading"><div><h2>هوية العيادة</h2><p className="muted">تُستخدم هذه البيانات في رأس التقارير الطبية والإيصالات. التغيير مسجل باسم المستخدم ووقته.</p></div></div>
    {error && <div className="notice error" role="alert">{error}</div>}
    <form className="form-stack clinic-settings-form" onSubmit={submit}>
      <label>اسم العيادة<input required minLength={2} maxLength={180} value={profile.name} onChange={e=>update('name',e.target.value)}/></label>
      <div className="form-row"><label>رقم الهاتف<input maxLength={40} value={profile.phone} onChange={e=>update('phone',e.target.value)} placeholder="+20…"/></label><label>البريد الإلكتروني<input type="email" maxLength={160} value={profile.email || ''} onChange={e=>update('email',e.target.value)}/></label></div>
      <label>العنوان<textarea rows={3} maxLength={2000} value={profile.address || ''} onChange={e=>update('address',e.target.value)}/></label>
      <div className="form-row"><label>رقم الترخيص<input maxLength={100} value={profile.license_number || ''} onChange={e=>update('license_number',e.target.value)}/></label><div className="fixed-currency-field"><span>العملة المالية</span><strong>الجنيه المصري (EGP · ج.م.)</strong><small>عملة ثابتة للنظام بالكامل، ولا يوجد خيار للدولار أو العملات الأجنبية.</small></div></div>
      <div className="clinic-settings-footer"><small className="muted">التعديلات لا تغيّر سجلات الفواتير السابقة أو المبالغ المحفوظة.</small><button type="submit" className="primary" disabled={saving}>{saving?'جارٍ الحفظ…':'حفظ بيانات العيادة'}</button></div>
    </form>
    {message && <div className="inline-success">{message}</div>}
  </section>;
}
