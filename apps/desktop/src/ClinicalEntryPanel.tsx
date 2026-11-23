import { useEffect, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { api } from './api';
import type { Pet, Visit, PetMedicalReport, InventoryItem } from './types';

type EntryKind = 'history' | 'vitals' | 'diagnosis' | 'prescription' | 'diagnostic' | 'procedure' | 'anesthesia' | 'vaccination' | 'followup' | 'hospitalization' | 'attachment';
const titles: Record<EntryKind,string> = {
  history:'تحديث التاريخ المرضي', vitals:'إضافة علامات حيوية', diagnosis:'إضافة تشخيص',
  prescription:'إضافة وصفة علاجية', diagnostic:'إضافة فحص تشخيصي', procedure:'إضافة إجراء / عملية', anesthesia:'تسجيل التخدير ومراقبته',
  vaccination:'تسجيل تطعيم', followup:'جدولة متابعة', hospitalization:'تسجيل دخول المستشفى', attachment:'إرفاق ملف طبي',
};

export default function ClinicalEntryPanel({ pet, visits, report, permissions, isAdmin, onChanged }: {
  pet: Pet; visits: Visit[]; report: PetMedicalReport | null; permissions: string[]; isAdmin: boolean; onChanged: () => Promise<void>;
}) {
  const [active, setActive] = useState<EntryKind | null>(null);
  const [visitId, setVisitId] = useState(String(visits[0]?.id || ''));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [stockItems, setStockItems] = useState<InventoryItem[]>([]);
  const [stockItemsLoading, setStockItemsLoading] = useState(false);
  useEffect(() => { if (visits.length && !visits.some(v=>String(v.id)===visitId)) setVisitId(String(visits[0].id)); }, [visits, visitId]);
  const can = (key:string) => isAdmin || permissions.includes(key);
  const canDispenseStock = can('inventory.view') && can('inventory.create');
  useEffect(() => {
    let cancelled = false;
    if (!canDispenseStock) { setStockItems([]); setStockItemsLoading(false); return () => { cancelled = true; }; }
    if (active !== 'prescription' && active !== 'vaccination') { setStockItemsLoading(false); return () => { cancelled = true; }; }
    setStockItemsLoading(true);
    api.inventoryItems()
      .then(items => { if (!cancelled) setStockItems(items); })
      .catch(() => { if (!cancelled) setStockItems([]); })
      .finally(() => { if (!cancelled) setStockItemsLoading(false); });
    return () => { cancelled = true; };
  }, [canDispenseStock, active]);
  useEffect(() => {
    if (!active) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !saving) setActive(null);
    };
    window.addEventListener('keydown',handleKeyDown);
    return () => window.removeEventListener('keydown',handleKeyDown);
  },[active,saving]);

  function open(kind:EntryKind) { setError(''); setMessage(''); setActive(kind); if (!visitId && visits[0]) setVisitId(String(visits[0].id)); }
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault(); const form = event.currentTarget; const data = new FormData(form); const val=(name:string)=>String(data.get(name)||'').trim(); const optional=(name:string)=>val(name)||undefined; const numeric=(name:string)=>val(name)===''?undefined:Number(val(name)); const dateTime=(name:string)=>val(name)?new Date(val(name)).toISOString():undefined;
    setSaving(true); setError(''); setMessage('');
    try {
      const selectedVisit = Number(visitId);
      switch(active) {
        case 'history': {
          const lines=(name:string)=>val(name).split(/[\n,،]/).map(x=>x.trim()).filter(Boolean);
          await api.updateMedicalHistory(pet.id,{allergies:lines('allergies'),chronic_conditions:lines('chronic_conditions'),previous_diseases:lines('previous_diseases'),surgeries:lines('surgeries'),injuries:lines('injuries'),current_medications:lines('current_medications'),previous_medications:lines('previous_medications'),poisoning_history:lines('poisoning_history'),diet:optional('diet'),parasite_control:optional('parasite_control'),vaccination_summary:optional('vaccination_summary'),notes:optional('notes')});
          break;
        }
        case 'vitals': await api.addVital(selectedVisit,{weight_kg:numeric('weight_kg'),temperature_c:numeric('temperature_c'),heart_rate_bpm:numeric('heart_rate_bpm'),respiratory_rate_min:numeric('respiratory_rate_min'),mucous_membranes:optional('mucous_membranes'),crt_seconds:numeric('crt_seconds'),hydration:optional('hydration'),body_condition_score:numeric('body_condition_score'),pain_score:numeric('pain_score'),notes:optional('notes')}); break;
        case 'diagnosis': await api.addDiagnosis(selectedVisit,{name:val('name'),status:val('status'),notes:optional('notes')}); break;
        case 'prescription': {
          const stockItem = val('inventory_item_id');
          await api.addPrescription(selectedVisit,{
            medication_name:val('medication_name'),active_ingredient:optional('active_ingredient'),
            dose:val('dose'),route:val('route'),frequency:val('frequency'),duration:val('duration'),
            instructions:optional('instructions'),
            ...(stockItem ? {inventory_item_id:Number(stockItem),dispense_quantity:val('dispense_quantity')} : {}),
          });
          break;
        }
        case 'diagnostic': await api.addDiagnosticTest(selectedVisit,{test_name:val('test_name'),specimen:optional('specimen'),result:optional('result'),reference_range:optional('reference_range'),status:val('status'),performed_at:dateTime('performed_at'),notes:optional('notes')}); break;
        case 'procedure': await api.addProcedure(selectedVisit,{procedure_name:val('procedure_name'),performed_at:dateTime('performed_at'),surgeon:optional('surgeon'),anesthesia:optional('anesthesia'),findings:optional('findings'),complications:optional('complications'),notes:optional('notes')}); break;
        case 'anesthesia': {
          const observation = {heart_rate_bpm:numeric('monitor_hr'), respiratory_rate_min:numeric('monitor_rr'), spo2_percent:numeric('monitor_spo2'), etco2_mmhg:numeric('monitor_etco2'), bp_systolic_mmhg:numeric('monitor_sbp'), bp_diastolic_mmhg:numeric('monitor_dbp'), bp_mean_mmhg:numeric('monitor_map'), temperature_c:numeric('monitor_temp'), anesthetic_depth:optional('monitor_depth'), notes:optional('monitor_notes')};
          const hasObservation = Object.values(observation).some(value => value !== undefined);
          await api.addAnesthesiaRecord(selectedVisit,{
            procedure_id:numeric('procedure_id'), preanesthetic_assessment:optional('preanesthetic_assessment'), asa_status:optional('asa_status'),
            fasted_hours:numeric('fasted_hours'), premedication:optional('premedication'), induction_agent:optional('induction_agent'),
            induction_dose:numeric('induction_dose'), induction_dose_unit:optional('induction_dose_unit'), induction_route:optional('induction_route'),
            induction_at:dateTime('induction_at'), maintenance_agent:optional('maintenance_agent'), maintenance_mode:optional('maintenance_mode'),
            oxygen_flow_l_min:numeric('oxygen_flow_l_min'), airway_device:optional('airway_device'), airway_size:optional('airway_size'),
            analgesia:optional('analgesia'), fluid_therapy:optional('fluid_therapy'), complications:optional('complications'),
            recovery_status:optional('recovery_status'), recovered_at:dateTime('recovered_at'), recovery_notes:optional('recovery_notes'),
            anesthetist:optional('anesthetist'), notes:optional('notes'), initial_observation:hasObservation ? observation : undefined,
          });
          break;
        }
        case 'vaccination': {
          const stockItem = val('inventory_item_id');
          await api.addVaccination(pet.id,{
            vaccine_name:val('vaccine_name'),manufacturer:optional('manufacturer'),indication:optional('indication'),
            administered_at:new Date(val('administered_at')).toISOString(),dose_value:numeric('dose_value'),
            dose_unit:optional('dose_unit'),volume_ml:numeric('volume_ml'),concentration:optional('concentration'),
            route:optional('route'),injection_site:optional('injection_site'),lot_number:optional('lot_number'),
            batch_expiry:optional('batch_expiry'),booster_at:optional('booster_at')?new Date(val('booster_at')).toISOString():undefined,
            administered_by:optional('administered_by'),notes:optional('notes'),
            ...(stockItem ? {inventory_item_id:Number(stockItem),dispense_quantity:val('dispense_quantity')} : {}),
          });
          break;
        }
        case 'followup': await api.addFollowUp(pet.id,{due_at:new Date(val('due_at')).toISOString(),description:val('description'),visit_id:selectedVisit||undefined}); break;
        case 'hospitalization': await api.addHospitalization(pet.id,{admitted_at:optional('admitted_at')?new Date(val('admitted_at')).toISOString():undefined,reason:val('reason'),ward_or_cage:optional('ward_or_cage'),care_notes:optional('care_notes')}); break;
        case 'attachment': { const file=data.get('file'); if (!(file instanceof File)) throw new Error('اختر ملفًا قبل الحفظ.'); await api.uploadAttachment(pet.id,file,selectedVisit||undefined); break; }
        default: return;
      }
      await onChanged(); setActive(null); setMessage('تم حفظ السجل وتسجيل العملية في التدقيق.');
    } catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  const visitSelect = <label>الزيارة المرتبطة<select required value={visitId} onChange={e=>setVisitId(e.target.value)}><option value="">اختر زيارة</option>{visits.map(v=><option key={v.id} value={v.id}>{v.visit_code} — {v.chief_complaint}</option>)}</select></label>;
  const field=(label:string,name:string,required=false,type='text',placeholder='',defaultValue='')=><label>{label}<input name={name} type={type} required={required} placeholder={placeholder} defaultValue={defaultValue}/></label>;
  const area=(label:string,name:string,rows=2,defaultValue='')=><label>{label}<textarea name={name} rows={rows} defaultValue={defaultValue}/></label>;
  let fields:ReactNode=null;
  switch(active) {
    case 'history': {
      const h=report?.medical_history||{}; const asText=(key:string)=>Array.isArray(h[key])?h[key].join('، '):String(h[key]||'');
      fields=<>{area('الحساسية (افصل بفاصلة أو سطر)','allergies',2,asText('allergies'))}{area('الأمراض المزمنة','chronic_conditions',2,asText('chronic_conditions'))}{area('الأمراض السابقة','previous_diseases',2,asText('previous_diseases'))}{area('العمليات السابقة','surgeries',2,asText('surgeries'))}{area('الإصابات','injuries',2,asText('injuries'))}{area('الأدوية الحالية','current_medications',2,asText('current_medications'))}{area('الأدوية السابقة','previous_medications',2,asText('previous_medications'))}{area('تاريخ التسمم','poisoning_history',2,asText('poisoning_history'))}{field('النظام الغذائي','diet',false,'text','',String(h.diet||''))}{field('مكافحة الطفيليات','parasite_control',false,'text','',String(h.parasite_control||''))}{area('ملخص التطعيمات','vaccination_summary',2,String(h.vaccination_summary||''))}{area('ملاحظات','notes',2,String(h.notes||''))}{<p className="muted">تُستبدل القيم الحالية بالبيانات المدخلة؛ أدخل محتوى القوائم كاملًا.</p>}</>;
      break;
    }
    case 'vitals': fields=<>{visits.length?visitSelect:<p className="muted">أنشئ زيارة أولًا قبل إضافة العلامات الحيوية.</p>}{field('الوزن (kg)','weight_kg',false,'number')}{field('درجة الحرارة (°C)','temperature_c',false,'number')}{field('معدل ضربات القلب / دقيقة','heart_rate_bpm',false,'number')}{field('معدل التنفس / دقيقة','respiratory_rate_min',false,'number')}{field('الأغشية المخاطية','mucous_membranes')}{field('CRT بالثواني','crt_seconds',false,'number')}{field('حالة الترطيب','hydration')}{field('Body Condition Score','body_condition_score',false,'number')}{field('Pain Score','pain_score',false,'number')}{area('ملاحظات','notes')}</>; break;
    case 'diagnosis': fields=<>{visits.length?visitSelect:null}{field('اسم التشخيص','name',true)}<label>الحالة<select name="status"><option value="differential">تفريقي</option><option value="suspected">مشتبه</option><option value="confirmed">مؤكد</option><option value="ruled_out">مستبعد</option></select></label>{area('ملاحظات','notes')}</>; break;
    case 'prescription': fields=<>{visits.length?visitSelect:null}{field('اسم الدواء','medication_name',true)}{field('المادة الفعالة','active_ingredient')}{field('الجرعة','dose',true)}{field('طريقة الإعطاء','route',true)}{field('التكرار','frequency',true)}{field('المدة','duration',true)}{area('تعليمات إضافية','instructions')}
      {canDispenseStock && <><label>صرف من مخزون العيادة (اختياري)<select name="inventory_item_id" defaultValue=""><option value="">وصفة فقط — دون خصم مخزون</option>{stockItems.filter(item=>item.is_active&&item.category==='medication'&&Number(item.available_quantity)>0).map(item=><option key={item.id} value={item.id}>{item.sku} — {item.name} (متاح {item.available_quantity} {item.stock_unit})</option>)}</select></label><label>كمية الصرف بوحدة المخزون<input name="dispense_quantity" type="number" min="0.001" step="0.001" placeholder="أدخل الكمية عند اختيار صنف من المخزون"/></label><small className="muted">{stockItemsLoading?'جاري تحميل أصناف المخزون…':'عند اختيار صنف، سيُخصم المقدار من أقرب دفعات الصلاحية أولًا (FEFO). يلزم إدخال كمية الصرف.'}</small></>}
    </>; break;
    case 'diagnostic': fields=<>{visits.length?visitSelect:null}{field('اسم الفحص','test_name',true)}{field('العينة','specimen')}<label>الحالة<select name="status"><option value="pending">قيد الانتظار</option><option value="completed">مكتمل</option><option value="cancelled">ملغى</option></select></label>{area('النتيجة','result')}{field('النطاق المرجعي','reference_range')}{field('تاريخ إجراء الفحص','performed_at',false,'datetime-local')}{area('ملاحظات','notes')}</>; break;
    case 'procedure': fields=<>{visits.length?visitSelect:null}{field('اسم الإجراء / العملية','procedure_name',true)}{field('تاريخ التنفيذ','performed_at',false,'datetime-local')}{field('الجراح / الطبيب','surgeon')}{area('التخدير','anesthesia')}{area('النتائج','findings')}{area('المضاعفات','complications')}{area('ملاحظات','notes')}</>; break;
    case 'anesthesia': fields=<>{visits.length?visitSelect:null}{field('رقم الإجراء المرتبط (اختياري)','procedure_id',false,'number')}{area('تقييم ما قبل التخدير','preanesthetic_assessment')}{<label>ASA Physical Status<select name="asa_status"><option value="">غير محدد</option>{['I','II','III','IV','V','VI','I-E','II-E','III-E','IV-E','V-E'].map(x=><option key={x}>{x}</option>)}</select></label>}{field('مدة الصيام (ساعة)','fasted_hours',false,'number')}{area('أدوية ما قبل التخدير','premedication')}{field('عامل الاستحثاث','induction_agent')}{field('جرعة الاستحثاث','induction_dose',false,'number')}{field('وحدة الجرعة','induction_dose_unit')}{field('طريق الإعطاء','induction_route')}{field('وقت الاستحثاث','induction_at',false,'datetime-local')}{field('عامل المحافظة','maintenance_agent')}{field('طريقة المحافظة','maintenance_mode')}{field('تدفق الأكسجين (L/min)','oxygen_flow_l_min',false,'number')}{field('جهاز مجرى الهواء','airway_device')}{field('مقاس الأنبوبة / الجهاز','airway_size')}{area('تسكين الألم','analgesia')}{area('العلاج بالسوائل','fluid_therapy')}{area('المضاعفات','complications')}{<label>حالة الإفاقة<select name="recovery_status"><option value="">غير محدد</option><option value="not_started">لم تبدأ</option><option value="recovering">في الإفاقة</option><option value="stable">مستقر</option><option value="recovered">اكتملت</option><option value="complicated">بها مضاعفات</option></select></label>}{field('وقت اكتمال الإفاقة','recovered_at',false,'datetime-local')}{area('ملاحظات الإفاقة','recovery_notes')}{field('طبيب التخدير','anesthetist')}{area('ملاحظات','notes')}<h4 className="wide">أول قراءة مراقبة (اختياري)</h4>{field('Heart rate','monitor_hr',false,'number')}{field('Respiratory rate','monitor_rr',false,'number')}{field('SpO₂ %','monitor_spo2',false,'number')}{field('EtCO₂ mmHg','monitor_etco2',false,'number')}{field('SBP mmHg','monitor_sbp',false,'number')}{field('DBP mmHg','monitor_dbp',false,'number')}{field('MAP mmHg','monitor_map',false,'number')}{field('Temperature °C','monitor_temp',false,'number')}{field('عمق التخدير','monitor_depth')}{area('ملاحظات المراقبة','monitor_notes')}</>; break;
    case 'vaccination': fields=<>{field('اسم اللقاح','vaccine_name',true)}{field('الشركة المصنعة','manufacturer')}{area('الاستطباب','indication')}{field('تاريخ الإعطاء','administered_at',true,'datetime-local')}{field('قيمة الجرعة','dose_value',false,'number')}{field('وحدة الجرعة','dose_unit')}{field('الحجم (ml)','volume_ml',false,'number')}{field('التركيز','concentration')}{field('طريقة الإعطاء','route')}{field('موضع الحقن','injection_site')}{field('رقم التشغيلة','lot_number')}{field('انتهاء التشغيلة','batch_expiry',false,'date')}
      {canDispenseStock && <><label>صرف من مخزون اللقاحات (اختياري)<select name="inventory_item_id" defaultValue=""><option value="">تسجيل التطعيم فقط — دون خصم مخزون</option>{stockItems.filter(item=>item.is_active&&item.category==='vaccine'&&Number(item.available_quantity)>0).map(item=><option key={item.id} value={item.id}>{item.sku} — {item.name} (متاح {item.available_quantity} {item.stock_unit})</option>)}</select></label><label>كمية الصرف بوحدة المخزون<input name="dispense_quantity" type="number" min="0.001" step="0.001" placeholder="أدخل الكمية عند اختيار لقاح من المخزون"/></label><small className="muted">عند اختيار لقاح من المخزون، سيختار النظام أقرب دفعة صلاحية صالحة يمكنها تغطية الجرعة كاملة، وسيملأ رقم التشغيلة وتاريخ انتهائها تلقائيًا.</small></>}
      {field('موعد الجرعة التالية','booster_at',false,'datetime-local')}{field('أُعطي بواسطة','administered_by')}{area('ملاحظات','notes')}</>; break;
    case 'followup': fields=<>{field('موعد المتابعة','due_at',true,'datetime-local')}{field('وصف المتابعة','description',true)}{visits.length?visitSelect:null}</>; break;
    case 'hospitalization': fields=<>{field('تاريخ ووقت الدخول','admitted_at',false,'datetime-local')}{field('سبب الدخول','reason',true)}{field('العنبر / القفص','ward_or_cage')}{area('خطة الرعاية','care_notes')}</>; break;
    case 'attachment': fields=<>{visits.length?visitSelect:null}<label>الملف الطبي<input name="file" type="file" required accept=".pdf,.jpg,.jpeg,.png,.webp,.txt,.csv"/></label><p className="muted">الحد الأقصى 25 MB. الأنواع المسموحة: PDF / صور / TXT / CSV.</p></>; break;
  }

  return <section className="panel clinical-entry-panel"><div className="panel-heading"><div><h3>إضافة وتحديث البيانات الطبية</h3><p className="muted">تظهر العمليات حسب الصلاحيات الممنوحة لحسابك.</p></div></div><div className="clinical-action-grid">
    {can('medical_history.edit') && can('medical_history.view') && <button type="button" onClick={()=>open('history')}>تحديث التاريخ المرضي</button>}
    {can('vitals.create') && <button type="button" disabled={!visits.length} onClick={()=>open('vitals')}>＋ علامات حيوية</button>}
    {can('diagnoses.create') && <button type="button" disabled={!visits.length} onClick={()=>open('diagnosis')}>＋ تشخيص</button>}
    {can('prescriptions.create') && <button type="button" disabled={!visits.length} onClick={()=>open('prescription')}>＋ وصفة علاجية</button>}
    {can('diagnostics.create') && <button type="button" disabled={!visits.length} onClick={()=>open('diagnostic')}>＋ فحص تشخيصي</button>}
    {can('procedures.create') && <button type="button" disabled={!visits.length} onClick={()=>open('procedure')}>＋ إجراء / عملية</button>}
    {can('anesthesia.create') && <button type="button" disabled={!visits.length} onClick={()=>open('anesthesia')}>＋ تخدير ومراقبة</button>}
    {can('vaccinations.create') && <button type="button" onClick={()=>open('vaccination')}>＋ تطعيم</button>}
    {can('followups.create') && <button type="button" onClick={()=>open('followup')}>＋ متابعة</button>}
    {can('hospitalization.create') && <button type="button" onClick={()=>open('hospitalization')}>＋ إيداع بالمستشفى</button>}
    {can('attachments.create') && <button type="button" onClick={()=>open('attachment')}>＋ مرفق طبي</button>}
  </div>{message && <div className="inline-success">{message}</div>}{error && <div className="notice error">{error}</div>}
    {active && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setActive(null)}}><section className="modal clinical-modal" role="dialog" aria-modal="true" aria-label={titles[active]}><div className="modal-heading"><h2>{titles[active]}</h2><button type="button" onClick={()=>setActive(null)}>×</button></div><form className="form-stack" onSubmit={submit}>{fields}<button className="primary full" disabled={saving || (['vitals','diagnosis','prescription','diagnostic','procedure','anesthesia'].includes(active) && !visits.length)}>{saving?'جارٍ الحفظ…':'حفظ السجل'}</button></form></section></div>}
  </section>;
}
