import { useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { PetMedicalReport } from './types';

type Kind = 'visit' | 'vital' | 'diagnosis' | 'prescription' | 'diagnostic' | 'procedure' | 'anesthesia' | 'anesthesia_observation' | 'vaccination' | 'followup';
type Row = Record<string, unknown> & { id: number };
type RecordRef = { kind: Kind; row: Row };
type Field = { key: string; label: string; type?: string; required?: boolean; options?: Array<[string,string]>; wide?: boolean };

const meta: Record<Kind, { label: string; module: string; singular: string }> = {
  visit: { label: 'الزيارات', module: 'visits', singular: 'زيارة' },
  vital: { label: 'العلامات الحيوية', module: 'vitals', singular: 'قراءة' },
  diagnosis: { label: 'التشخيصات', module: 'diagnoses', singular: 'تشخيص' },
  prescription: { label: 'الوصفات العلاجية', module: 'prescriptions', singular: 'وصفة' },
  diagnostic: { label: 'الفحوصات', module: 'diagnostics', singular: 'فحص' },
  procedure: { label: 'الإجراءات والعمليات', module: 'procedures', singular: 'إجراء' },
  anesthesia: { label: 'سجلات التخدير', module: 'anesthesia', singular: 'سجل تخدير' },
  anesthesia_observation: { label: 'قراءات مراقبة التخدير', module: 'anesthesia', singular: 'قراءة مراقبة' },
  vaccination: { label: 'التطعيمات', module: 'vaccinations', singular: 'تطعيم' },
  followup: { label: 'المتابعات', module: 'followups', singular: 'متابعة' },
};

function fieldsFor(kind: Kind): Field[] {
  switch (kind) {
    case 'visit': return [
      {key:'chief_complaint',label:'الشكوى الرئيسية',required:true,wide:true},
      {key:'history',label:'التاريخ المرضي',type:'textarea',wide:true},
      {key:'subjective',label:'Subjective',type:'textarea',wide:true},
      {key:'objective',label:'Objective',type:'textarea',wide:true},
      {key:'assessment',label:'التقييم',type:'textarea',wide:true},
      {key:'plan',label:'الخطة العلاجية',type:'textarea',wide:true},
      {key:'visited_at',label:'تاريخ الزيارة',type:'datetime-local',required:true},
      {key:'follow_up_at',label:'موعد المتابعة',type:'datetime-local'},
    ];
    case 'vital': return [
      {key:'weight_kg',label:'الوزن (kg)',type:'number'}, {key:'temperature_c',label:'الحرارة (°C)',type:'number'},
      {key:'heart_rate_bpm',label:'النبض / دقيقة',type:'number'}, {key:'respiratory_rate_min',label:'التنفس / دقيقة',type:'number'},
      {key:'mucous_membranes',label:'الأغشية المخاطية'}, {key:'crt_seconds',label:'CRT بالثواني',type:'number'},
      {key:'hydration',label:'الترطيب'}, {key:'body_condition_score',label:'BCS (1–9)',type:'number'},
      {key:'pain_score',label:'Pain score (0–10)',type:'number'}, {key:'notes',label:'ملاحظات',type:'textarea',wide:true},
    ];
    case 'diagnosis': return [
      {key:'name',label:'اسم التشخيص',required:true},
      {key:'status',label:'حالة التشخيص',type:'select',options:[['differential','تفريقي'],['suspected','مشتبه'],['confirmed','مؤكد'],['ruled_out','مستبعد']]},
      {key:'notes',label:'ملاحظات',type:'textarea',wide:true},
    ];
    case 'prescription': return [
      {key:'medication_name',label:'اسم الدواء',required:true}, {key:'active_ingredient',label:'المادة الفعالة'},
      {key:'dose',label:'الجرعة',required:true}, {key:'route',label:'طريقة الإعطاء',required:true},
      {key:'frequency',label:'التكرار',required:true}, {key:'duration',label:'المدة',required:true},
      {key:'instructions',label:'تعليمات',type:'textarea',wide:true},
    ];
    case 'diagnostic': return [
      {key:'test_name',label:'اسم الفحص',required:true}, {key:'specimen',label:'العينة'},
      {key:'status',label:'الحالة',type:'select',options:[['pending','قيد الانتظار'],['completed','مكتمل'],['cancelled','ملغى'],['abnormal','غير طبيعي'],['normal','طبيعي']]},
      {key:'performed_at',label:'تاريخ الفحص',type:'datetime-local'}, {key:'result',label:'النتيجة',type:'textarea',wide:true},
      {key:'reference_range',label:'النطاق المرجعي'}, {key:'notes',label:'ملاحظات',type:'textarea',wide:true},
    ];
    case 'procedure': return [
      {key:'procedure_name',label:'اسم الإجراء',required:true}, {key:'performed_at',label:'تاريخ التنفيذ',type:'datetime-local'},
      {key:'surgeon',label:'الجراح / الطبيب'}, {key:'anesthesia',label:'التخدير',type:'textarea',wide:true},
      {key:'findings',label:'النتائج',type:'textarea',wide:true}, {key:'complications',label:'المضاعفات',type:'textarea',wide:true},
      {key:'notes',label:'ملاحظات',type:'textarea',wide:true},
    ];
    case 'anesthesia': return [
      {key:'asa_status',label:'ASA Status',type:'select',options:[['','غير محدد'],['I','I'],['II','II'],['III','III'],['IV','IV'],['V','V'],['VI','VI'],['I-E','I-E'],['II-E','II-E'],['III-E','III-E'],['IV-E','IV-E'],['V-E','V-E']]},
      {key:'fasted_hours',label:'ساعات الصيام',type:'number'}, {key:'preanesthetic_assessment',label:'تقييم ما قبل التخدير',type:'textarea',wide:true},
      {key:'premedication',label:'Premedication',type:'textarea',wide:true}, {key:'induction_agent',label:'عامل الاستحثاث'},
      {key:'induction_dose',label:'جرعة الاستحثاث',type:'number'}, {key:'induction_dose_unit',label:'وحدة الجرعة'},
      {key:'induction_route',label:'طريق الإعطاء'}, {key:'induction_at',label:'وقت الاستحثاث',type:'datetime-local'},
      {key:'maintenance_agent',label:'عامل المحافظة'}, {key:'maintenance_mode',label:'طريقة المحافظة'},
      {key:'oxygen_flow_l_min',label:'تدفق الأكسجين L/min',type:'number'}, {key:'airway_device',label:'جهاز مجرى الهواء'},
      {key:'airway_size',label:'مقاس الجهاز'}, {key:'analgesia',label:'تسكين الألم',type:'textarea',wide:true},
      {key:'fluid_therapy',label:'العلاج بالسوائل',type:'textarea',wide:true}, {key:'complications',label:'المضاعفات',type:'textarea',wide:true},
      {key:'recovery_status',label:'حالة الإفاقة',type:'select',options:[['','غير محدد'],['not_started','لم تبدأ'],['recovering','في الإفاقة'],['stable','مستقر'],['recovered','اكتملت'],['complicated','بها مضاعفات']]},
      {key:'recovered_at',label:'وقت اكتمال الإفاقة',type:'datetime-local'}, {key:'recovery_notes',label:'ملاحظات الإفاقة',type:'textarea',wide:true},
      {key:'anesthetist',label:'طبيب التخدير'}, {key:'notes',label:'ملاحظات',type:'textarea',wide:true},
    ];
    case 'anesthesia_observation': return [
      {key:'recorded_at',label:'تاريخ ووقت القراءة',type:'datetime-local'},
      {key:'heart_rate_bpm',label:'Heart rate / min',type:'number'},
      {key:'respiratory_rate_min',label:'Respiratory rate / min',type:'number'},
      {key:'spo2_percent',label:'SpO₂ %',type:'number'},
      {key:'etco2_mmhg',label:'EtCO₂ mmHg',type:'number'},
      {key:'bp_systolic_mmhg',label:'ضغط الدم الانقباضي',type:'number'},
      {key:'bp_diastolic_mmhg',label:'ضغط الدم الانبساطي',type:'number'},
      {key:'bp_mean_mmhg',label:'متوسط ضغط الدم',type:'number'},
      {key:'temperature_c',label:'الحرارة °C',type:'number'},
      {key:'anesthetic_depth',label:'عمق التخدير'},
      {key:'notes',label:'ملاحظات',type:'textarea',wide:true},
    ];
    case 'vaccination': return [
      {key:'vaccine_name',label:'اسم اللقاح',required:true}, {key:'manufacturer',label:'الشركة المصنعة'},
      {key:'indication',label:'الاستطباب',type:'textarea',wide:true},
      {key:'administered_at',label:'تاريخ الإعطاء',type:'datetime-local',required:true},
      {key:'dose_value',label:'قيمة الجرعة',type:'number'}, {key:'dose_unit',label:'وحدة الجرعة'},
      {key:'volume_ml',label:'الحجم (ml)',type:'number'}, {key:'concentration',label:'التركيز'},
      {key:'route',label:'طريقة الإعطاء'}, {key:'injection_site',label:'موضع الحقن'},
      {key:'lot_number',label:'رقم التشغيلة'}, {key:'batch_expiry',label:'انتهاء التشغيلة',type:'date'},
      {key:'booster_at',label:'موعد الجرعة التالية',type:'datetime-local'}, {key:'administered_by',label:'أُعطي بواسطة'},
      {key:'notes',label:'ملاحظات',type:'textarea',wide:true},
    ];
    case 'followup': return [
      {key:'due_at',label:'موعد المتابعة',type:'datetime-local',required:true},
      {key:'description',label:'الوصف',required:true,wide:true},
      {key:'status',label:'الحالة',type:'select',options:[['pending','معلقة'],['completed','مكتملة'],['cancelled','ملغاة'],['missed','لم تتم']]},
      {key:'visit_id',label:'رقم الزيارة المرتبطة',type:'number'},
    ];
  }
}

function localDateTime(value: unknown): string {
  if (!value) return '';
  const date = new Date(String(value));
  if (Number.isNaN(date.getTime())) return '';
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0,16);
}

function initialValue(row: Row, field: Field): string {
  const value = row[field.key];
  if (value === null || value === undefined) return '';
  if (field.type === 'datetime-local') return localDateTime(value);
  if (field.type === 'date') return String(value).slice(0,10);
  return String(value);
}

function payloadValue(field: Field, value: string): unknown {
  if (!value.trim()) return undefined;
  if (field.type === 'datetime-local') return new Date(value).toISOString();
  if (field.type === 'date') return value;
  if (field.type === 'number') return Number(value);
  return value.trim();
}

function summary(kind: Kind, row: Row): string {
  switch (kind) {
    case 'visit': return `${String(row.visit_code || `#${row.id}`)} · ${String(row.chief_complaint || '')}`;
    case 'vital': return `وزن ${row.weight_kg ?? '—'} kg · حرارة ${row.temperature_c ?? '—'} °C`;
    case 'diagnosis': return `${String(row.name || '')} · ${String(row.status || '')}`;
    case 'prescription': return `${String(row.medication_name || '')} · ${String(row.dose || '')}`;
    case 'diagnostic': return `${String(row.test_name || '')} · ${String(row.status || '')}`;
    case 'procedure': return String(row.procedure_name || 'إجراء');
    case 'anesthesia': return `ASA ${String(row.asa_status || '—')} · ${String(row.induction_agent || 'تخدير')}`;
    case 'anesthesia_observation': return `HR ${String(row.heart_rate_bpm ?? '—')} · SpO₂ ${String(row.spo2_percent ?? '—')}% · EtCO₂ ${String(row.etco2_mmhg ?? '—')}`;
    case 'vaccination': return `${String(row.vaccine_name || '')} · ${String(row.lot_number || 'دون رقم تشغيلة')}`;
    case 'followup': return `${String(row.description || '')} · ${String(row.status || '')}`;
  }
}

export default function ClinicalRecordsPanel({ report, permissions, isAdmin, onChanged }: {
  report: PetMedicalReport; permissions: string[]; isAdmin: boolean; onChanged: () => Promise<void>;
}) {
  const [editing, setEditing] = useState<RecordRef | null>(null);
  const [values, setValues] = useState<Record<string,string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [addingObservationFor, setAddingObservationFor] = useState<number | null>(null);
  useEffect(() => {
    if (!editing && addingObservationFor === null) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) { setEditing(null); setAddingObservationFor(null); }
    };
    window.addEventListener('keydown',handleKeyDown);
    return () => window.removeEventListener('keydown',handleKeyDown);
  },[editing,addingObservationFor,busy]);

  const records = useMemo(() => {
    const list: RecordRef[] = [];
    for (const visit of report.visits || []) {
      list.push({kind:'visit',row:visit as unknown as Row});
      for (const row of visit.vitals || []) list.push({kind:'vital',row:row as unknown as Row});
      for (const row of visit.diagnoses || []) list.push({kind:'diagnosis',row:row as unknown as Row});
      for (const row of visit.prescriptions || []) list.push({kind:'prescription',row:row as unknown as Row});
      for (const row of visit.diagnostic_tests || []) list.push({kind:'diagnostic',row:row as unknown as Row});
      for (const row of visit.procedures || []) list.push({kind:'procedure',row:row as unknown as Row});
      for (const entry of visit.anesthesia_records || []) {
        list.push({kind:'anesthesia',row:entry.record as unknown as Row});
        for (const observation of entry.observations || []) list.push({kind:'anesthesia_observation',row:observation as unknown as Row});
      }
    }
    for (const row of report.vaccinations || []) list.push({kind:'vaccination',row:row as unknown as Row});
    for (const row of report.followups || []) list.push({kind:'followup',row:row as unknown as Row});
    return list;
  }, [report]);

  const editableCount = records.filter(({kind}) => isAdmin || permissions.includes(`${meta[kind].module}.edit`)).length;
  const deletableCount = records.filter(({kind}) => isAdmin || permissions.includes(`${meta[kind].module}.delete`)).length;
  const canCreateObservation = isAdmin || permissions.includes('anesthesia.create');
  if (!editableCount && !deletableCount && !canCreateObservation) return null;

  function beginEdit(record: RecordRef) {
    const next: Record<string,string> = {};
    for (const field of fieldsFor(record.kind)) next[field.key] = initialValue(record.row, field);
    setValues(next); setEditing(record); setAddingObservationFor(null); setError(''); setMessage('');
  }

  function beginAddObservation(recordId: number) {
    const offset = new Date().getTimezoneOffset() * 60000;
    const localNow = new Date(Date.now() - offset).toISOString().slice(0,16);
    const next: Record<string,string> = {};
    for (const field of fieldsFor('anesthesia_observation')) next[field.key] = field.key === 'recorded_at' ? localNow : '';
    setValues(next);
    setEditing(null);
    setAddingObservationFor(recordId);
    setError('');
    setMessage('');
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!editing) return;
    setBusy(true); setError('');
    try {
      const fields = fieldsFor(editing.kind);
      const body: Record<string,unknown> = {};
      for (const field of fields) {
        const value = payloadValue(field, values[field.key] ?? '');
        if (value !== undefined) body[field.key] = value;
        else if (!field.required) body[field.key] = null;
      }
      switch (editing.kind) {
        case 'visit': await api.updateVisit(editing.row.id, body); break;
        case 'vital': await api.updateVital(editing.row.id, body); break;
        case 'diagnosis': await api.updateDiagnosis(editing.row.id, body); break;
        case 'prescription': await api.updatePrescription(editing.row.id, body); break;
        case 'diagnostic': await api.updateDiagnosticTest(editing.row.id, body); break;
        case 'procedure': await api.updateProcedure(editing.row.id, body); break;
        case 'anesthesia': await api.updateAnesthesiaRecord(editing.row.id, body); break;
        case 'anesthesia_observation': await api.updateAnesthesiaObservation(editing.row.id, body); break;
        case 'vaccination': await api.updateVaccination(editing.row.id, body); break;
        case 'followup': await api.updateFollowUp(editing.row.id, body); break;
      }
      setEditing(null); setAddingObservationFor(null); setMessage('تم تحديث السجل وتوثيق التعديلات في سجل التدقيق.'); await onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function saveObservation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (addingObservationFor === null) return;
    setBusy(true); setError(''); setMessage('');
    try {
      const body: Record<string,unknown> = {};
      for (const field of fieldsFor('anesthesia_observation')) {
        const value = payloadValue(field, values[field.key] ?? '');
        if (value !== undefined) body[field.key] = value;
      }
      const hasReading = fieldsFor('anesthesia_observation')
        .filter(field => field.key !== 'recorded_at')
        .some(field => body[field.key] !== undefined && body[field.key] !== null && body[field.key] !== '');
      if (!hasReading) throw new Error('أدخل قراءة مراقبة واحدة على الأقل قبل الحفظ.');
      await api.addAnesthesiaObservation(addingObservationFor, body);
      setAddingObservationFor(null);
      setMessage('تمت إضافة قراءة المراقبة إلى سجل التخدير.');
      await onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(record: RecordRef) {
    if (!window.confirm(`تأكيد حذف ${meta[record.kind].singular}؟ سيتم تسجيل الحذف في سجل التدقيق.`)) return;
    setBusy(true); setError(''); setMessage('');
    try {
      switch (record.kind) {
        case 'visit': await api.deleteVisit(record.row.id); break;
        case 'vital': await api.deleteVital(record.row.id); break;
        case 'diagnosis': await api.deleteDiagnosis(record.row.id); break;
        case 'prescription': await api.deletePrescription(record.row.id); break;
        case 'diagnostic': await api.deleteDiagnosticTest(record.row.id); break;
        case 'procedure': await api.deleteProcedure(record.row.id); break;
        case 'anesthesia': await api.deleteAnesthesiaRecord(record.row.id); break;
        case 'anesthesia_observation': await api.deleteAnesthesiaObservation(record.row.id); break;
        case 'vaccination': await api.deleteVaccination(record.row.id); break;
        case 'followup': await api.deleteFollowUp(record.row.id); break;
      }
      setMessage('تم حذف السجل مع الاحتفاظ بأثر العملية في سجل التدقيق.'); await onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="panel clinical-manage-panel">
    <div className="panel-heading"><div><h3>إدارة السجلات الطبية</h3><p className="muted">التعديل والحذف يخضعان لصلاحية كل وحدة على حدة، وكل عملية موثقة.</p></div></div>
    {message && <div className="inline-success">{message}</div>}{error && <div className="notice error">{error}</div>}
    <div className="clinical-record-manage-list">
      {records.map(record => {
        const module = meta[record.kind].module;
        const allowEdit = isAdmin || permissions.includes(`${module}.edit`);
        const allowDelete = isAdmin || permissions.includes(`${module}.delete`);
        if (!allowEdit && !allowDelete) return null;
        return <div className="clinical-record-manage-row" key={`${record.kind}-${record.row.id}`}>
          <div><span className="record-kind">{meta[record.kind].singular}</span><b>{summary(record.kind, record.row)}</b><small>#{record.row.id}</small></div>
          <div className="table-actions">{record.kind === 'anesthesia' && canCreateObservation && <button type="button" className="text-button" disabled={busy} onClick={() => beginAddObservation(record.row.id)}>＋ قراءة مراقبة</button>}{allowEdit && <button type="button" className="text-button" disabled={busy} onClick={() => beginEdit(record)}>تعديل</button>}{allowDelete && <button type="button" className="text-button refund-link" disabled={busy} onClick={() => void remove(record)}>حذف</button>}</div>
        </div>;
      })}
      {!records.length && <p className="muted">لا توجد سجلات قابلة للإدارة.</p>}
    </div>
    {addingObservationFor !== null && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget && !busy)setAddingObservationFor(null)}}><section className="modal clinical-modal" role="dialog" aria-modal="true" aria-label="إضافة قراءة مراقبة للتخدير"><div className="modal-heading"><h2>إضافة قراءة مراقبة للتخدير</h2><button type="button" onClick={()=>setAddingObservationFor(null)} disabled={busy} aria-label="إغلاق">×</button></div><form className="form-stack" onSubmit={saveObservation}><div className="clinical-edit-grid">{fieldsFor('anesthesia_observation').map(field => <label className={field.wide?'wide':''} key={field.key}>{field.label}{field.type==='textarea' ? <textarea rows={3} value={values[field.key] ?? ''} onChange={e=>setValues(v=>({...v,[field.key]:e.target.value}))}/> : <input type={field.type || 'text'} step={field.type==='number'?'any':undefined} value={values[field.key] ?? ''} onChange={e=>setValues(v=>({...v,[field.key]:e.target.value}))}/>}</label>)}</div><button className="primary full" disabled={busy}>{busy?'جارٍ الحفظ…':'حفظ قراءة المراقبة'}</button></form></section></div>}
    {editing && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setEditing(null)}}><section className="modal clinical-modal" role="dialog" aria-modal="true" aria-label={`تعديل ${meta[editing.kind].singular}`}><div className="modal-heading"><h2>تعديل {meta[editing.kind].singular}</h2><button type="button" onClick={()=>setEditing(null)}>×</button></div><form className="form-stack" onSubmit={save}><div className="clinical-edit-grid">{fieldsFor(editing.kind).map(field => <label className={field.wide?'wide':''} key={field.key}>{field.label}{field.type==='textarea' ? <textarea rows={3} required={field.required} value={values[field.key] ?? ''} onChange={e=>setValues(v=>({...v,[field.key]:e.target.value}))}/> : field.type==='select' ? <select required={field.required} value={values[field.key] ?? ''} onChange={e=>setValues(v=>({...v,[field.key]:e.target.value}))}>{field.options?.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select> : <input type={field.type || 'text'} step={field.type==='number'?'any':undefined} required={field.required} value={values[field.key] ?? ''} onChange={e=>setValues(v=>({...v,[field.key]:e.target.value}))}/>}</label>)}</div><button className="primary full" disabled={busy}>{busy?'جارٍ الحفظ…':'حفظ التعديل'}</button></form></section></div>}
  </section>;
}
