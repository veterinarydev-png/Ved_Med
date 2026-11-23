import { useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { ClinicProfile, Invoice, InvoiceDetail } from './types';

type EntryMode = 'payment' | 'refund' | null;

export default function FinancePage({ canCreate, canPay, canRefund, canPrint, clinicProfile }: {canCreate:boolean; canPay:boolean; canRefund:boolean; canPrint:boolean; clinicProfile:ClinicProfile}) {
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [selected, setSelected] = useState<Invoice | null>(null);
  const [details, setDetails] = useState<InvoiceDetail | null>(null);
  const [entryMode, setEntryMode] = useState<EntryMode>(null);
  const [amount, setAmount] = useState('');
  const [method, setMethod] = useState('cash');
  const [creating, setCreating] = useState(false);
  const [newInvoice, setNewInvoice] = useState({visit_id:'',items:[{id:'item-1',description:'كشف / خدمة',quantity:'1',unit_price:''}],discount:'0'});
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  useEffect(() => {
    if (!creating && !details && !(selected && entryMode)) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || busy) return;
      if (creating) setCreating(false);
      else if (selected && entryMode) { setSelected(null); setEntryMode(null); }
      else setDetails(null);
    };
    window.addEventListener('keydown',handleKeyDown);
    return () => window.removeEventListener('keydown',handleKeyDown);
  },[creating,details,selected,entryMode,busy]);

  async function load() { setLoading(true); setError(''); try { setInvoices(await api.invoices()); } catch(e) { setError((e as Error).message); } finally { setLoading(false); } }
  useEffect(() => { void load(); }, []);
  const total = useMemo(() => invoices.reduce((n,x)=>n+Number(x.total),0),[invoices]);
  const paid = useMemo(() => invoices.reduce((n,x)=>n+Number(x.paid),0),[invoices]);
  const outstanding = useMemo(() => invoices.reduce((n,x)=>n+Number(x.outstanding),0),[invoices]);
  const draftSubtotal = useMemo(() => newInvoice.items.reduce((sum,item) => {
    const quantity = Number(item.quantity);
    const unitPrice = Number(item.unit_price);
    return sum + (Number.isFinite(quantity) && Number.isFinite(unitPrice) ? Math.max(0,quantity) * Math.max(0,unitPrice) : 0);
  },0),[newInvoice.items]);
  const draftDiscount = Math.min(draftSubtotal,Math.max(0,Number(newInvoice.discount)||0));
  const draftTotal = Math.max(0,draftSubtotal-draftDiscount);
  function updateInvoiceItem(id:string,patch:Partial<{description:string;quantity:string;unit_price:string}>) {
    setNewInvoice(current => ({...current,items:current.items.map(item => item.id===id ? {...item,...patch} : item)}));
  }
  function addInvoiceItem() {
    setNewInvoice(current => ({...current,items:[...current.items,{id:crypto.randomUUID(),description:'',quantity:'1',unit_price:''}]}));
  }
  function removeInvoiceItem(id:string) {
    setNewInvoice(current => current.items.length<=1 ? current : {...current,items:current.items.filter(item=>item.id!==id)});
  }

  async function recordEntry(event: FormEvent) {
    event.preventDefault(); if(!selected || !entryMode) return; setBusy(true); setError(''); setMessage('');
    try {
      if (entryMode === 'payment') await api.addPayment(selected.id, amount, method);
      else await api.addRefund(selected.id, amount, method);
      setSelected(null); setEntryMode(null); setAmount(''); setMessage(entryMode === 'payment' ? 'تم تسجيل الدفعة.' : 'تم تسجيل الاسترداد.'); await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function createInvoice(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(''); setMessage('');
    try {
      const items = newInvoice.items.map(item => ({description:item.description.trim(),quantity:item.quantity,unit_price:item.unit_price}));
      if (!items.length || items.some(item => !item.description || !item.quantity || !item.unit_price)) throw new Error('أكمل وصف وكمية وسعر كل بند قبل إنشاء الفاتورة.');
      await api.createInvoice({visit_id:Number(newInvoice.visit_id), items, discount:String(draftDiscount)});
      setCreating(false); setNewInvoice({visit_id:'',items:[{id:'item-1',description:'كشف / خدمة',quantity:'1',unit_price:''}],discount:'0'}); setMessage('تم إنشاء الفاتورة.'); await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const moneyLabel = (v: string|number, _legacyCurrency?: string) => `${Number(v).toLocaleString('en-US',{maximumFractionDigits:2})} ج.م.`;
  const statusLabel = (s:string) => s==='paid'?'مدفوعة':s==='partial'?'مدفوعة جزئيًا':s==='refunded'?'مستردة':'غير مدفوعة';
  async function openDetails(invoice:Invoice) {
    setError(''); setMessage('');
    setDetailLoading(true);
    try { setDetails(await api.invoiceDetail(invoice.id)); }
    catch(e) { setError((e as Error).message); }
    finally { setDetailLoading(false); }
  }

  async function printDetails() {
    if (!details || !canPrint) return;
    setError('');
    try {
      await api.logInvoicePrint(details.id);
      const reset = () => document.body.classList.remove('vetmed-print-invoice');
      document.body.classList.add('vetmed-print-invoice');
      window.addEventListener('afterprint', reset, {once:true});
      window.setTimeout(reset, 30000);
      window.print();
    } catch(e) { setError((e as Error).message); }
  }

  const methodLabel = (method:string) => ({cash:'نقدي',card:'بطاقة',bank_transfer:'تحويل بنكي',wallet:'محفظة إلكترونية'}[method] || method);
  return <>
    <div className="stats-grid finance-stats"><div className="stat-card"><span>إجمالي الفواتير</span><strong>{moneyLabel(total)}</strong><small>{invoices.length} فاتورة</small></div><div className="stat-card"><span>المبالغ المحصلة</span><strong className="online-text">{moneyLabel(paid)}</strong><small>صافي المقبوضات بعد الاسترداد</small></div><div className="stat-card"><span>المبالغ المستحقة</span><strong>{moneyLabel(outstanding)}</strong><small>المتبقي على العملاء</small></div></div>
    <section className="panel"><div className="panel-heading"><div><h2>الفواتير والمدفوعات</h2><p className="muted">هذه البيانات لا تظهر إلا لمن يملك صلاحية finance.view.</p></div><div className="heading-actions">{canCreate && <button type="button" className="primary" onClick={()=>setCreating(true)} disabled={busy}>＋ إنشاء فاتورة</button>}<button type="button" className="secondary" onClick={() => void load()} disabled={loading}>{loading ? "جارٍ التحديث…" : "تحديث ↻"}</button></div></div>
      {loading ? <div className="timeline-loading"><span className="loading-spinner"/> جاري تحميل الفواتير…</div> : invoices.length===0 ? <div className="empty-state compact"><div className="empty-icon">🧾</div><p>لا توجد فواتير مسجلة حتى الآن.</p>{canCreate && <button type="button" className="secondary" onClick={()=>setCreating(true)}>إنشاء أول فاتورة</button>}</div> : <div className="table-wrap"><table><thead><tr><th>رقم الفاتورة</th><th>المالك / الحيوان</th><th>الإجمالي</th><th>المدفوع</th><th>المتبقي</th><th>الحالة</th><th>الإجراء</th></tr></thead><tbody>{invoices.map(i=><tr key={i.id}><td><span className="code-pill">{i.invoice_code}</span><small className="block-sub">{i.visit_code}</small></td><td>{i.owner_name} / {i.pet_name}</td><td>{moneyLabel(i.total,i.currency)}</td><td>{moneyLabel(i.paid,i.currency)}</td><td>{moneyLabel(i.outstanding,i.currency)}</td><td><span className={i.status==='paid'?'active-pill':'status-pill'}>{statusLabel(i.status)}</span></td><td><div className="table-actions"><button type="button" className="text-button" disabled={detailLoading || busy} onClick={() => void openDetails(i)}>{detailLoading ? "جارٍ التحميل…" : "تفاصيل"}</button>{canPay && Number(i.outstanding)>0 && <button type="button" className="text-button" disabled={busy} onClick={()=>{setSelected(i);setEntryMode('payment');setAmount(i.outstanding);}}>دفعة</button>}{canRefund && Number(i.paid)>0 && <button type="button" className="text-button refund-link" disabled={busy} onClick={()=>{setSelected(i);setEntryMode('refund');setAmount(i.paid);}}>استرداد</button>}</div></td></tr>)}</tbody></table></div>}
    </section>
    {details && <div className="modal-backdrop invoice-detail-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setDetails(null)}}><section className="modal invoice-detail-modal" role="dialog" aria-modal="true" aria-label={`تفاصيل الفاتورة ${details.invoice_code}`}><div className="modal-heading no-print"><h2>تفاصيل الفاتورة — {details.invoice_code}</h2><div className="heading-actions">{canPrint && <button type="button" className="primary" onClick={() => void printDetails()}>طباعة الإيصال / PDF</button>}<button type="button" onClick={()=>setDetails(null)}>×</button></div></div><div className="invoice-print-area" dir="rtl"><div className="invoice-print-brand"><strong>{details.clinic_name}</strong><span>فاتورة / إيصال مالي</span></div><div className="invoice-clinic-contact">{details.clinic_phone && <span>الهاتف: {details.clinic_phone}</span>}{details.clinic_email && <span>البريد: {details.clinic_email}</span>}{details.clinic_address && <span>العنوان: {details.clinic_address}</span>}{details.clinic_license_number && <span>الترخيص: {details.clinic_license_number}</span>}</div><div className="invoice-print-meta"><div><b>رقم الفاتورة</b><span>{details.invoice_code}</span></div><div><b>تاريخ الإصدار</b><span>{new Date(details.created_at).toLocaleString('ar-EG')}</span></div><div><b>رقم الزيارة</b><span>{details.visit_code}</span></div></div><div className="invoice-customer"><h3>بيانات العميل والحيوان</h3><p>المالك: <b>{details.owner_name}</b> · الهاتف: <b dir="ltr">{details.owner_phone}</b></p><p>الحيوان: <b>{details.pet_name}</b> · النوع: <b>{details.pet_species}</b></p></div><h3 className="invoice-section-title">بنود الفاتورة</h3><table className="invoice-detail-table"><thead><tr><th>الوصف</th><th>الكمية</th><th>سعر الوحدة</th><th>الإجمالي</th></tr></thead><tbody>{details.items.map(item=><tr key={item.id}><td>{item.description}</td><td>{item.quantity}</td><td>{moneyLabel(item.unit_price,details.currency)}</td><td>{moneyLabel(item.line_total,details.currency)}</td></tr>)}</tbody></table><div className="invoice-total-box"><p><span>الإجمالي قبل الخصم</span><b>{moneyLabel(details.subtotal,details.currency)}</b></p><p><span>الخصم</span><b>{moneyLabel(details.discount,details.currency)}</b></p><p className="grand-total"><span>الإجمالي النهائي</span><b>{moneyLabel(details.total,details.currency)}</b></p><p><span>صافي المدفوع</span><b>{moneyLabel(details.paid,details.currency)}</b></p><p><span>المتبقي</span><b>{moneyLabel(details.outstanding,details.currency)}</b></p></div><h3 className="invoice-section-title">سجل المدفوعات والاستردادات</h3>{details.payments.length ? <table className="invoice-detail-table"><thead><tr><th>التاريخ</th><th>العملية</th><th>الطريقة</th><th>المبلغ</th><th>المرجع</th></tr></thead><tbody>{details.payments.map(payment=><tr key={payment.id}><td>{new Date(payment.paid_at).toLocaleString('ar-EG')}</td><td>{payment.kind==='refund'?'استرداد':'دفعة'}</td><td>{methodLabel(payment.method)}</td><td>{moneyLabel(payment.amount,details.currency)}</td><td>{payment.reference || '—'}</td></tr>)}</tbody></table> : <p className="muted">لا توجد حركات مالية.</p>}<div className="invoice-print-footer">تم إصدار هذا الإيصال من نظام Vet med · العملة: جنيه مصري (ج.م.)</div></div></section></div>}
    {selected && entryMode && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget){setSelected(null);setEntryMode(null)}}}><section className="modal" role="dialog" aria-modal="true" aria-label={entryMode==='payment'?'تسجيل دفعة':'تسجيل استرداد'}><div className="modal-heading"><h2>{entryMode==='payment'?'تسجيل دفعة':'تسجيل استرداد'} — {selected.invoice_code}</h2><button type="button" onClick={()=>{setSelected(null);setEntryMode(null)}}>×</button></div><p className="muted">{entryMode==='payment'?'المتبقي: ':'صافي المدفوع: '}{moneyLabel(entryMode==='payment'?selected.outstanding:selected.paid,selected.currency)}</p><form className="form-stack" onSubmit={recordEntry}><label>المبلغ<input type="number" min="0.01" max={entryMode==='payment'?selected.outstanding:selected.paid} step="0.01" required value={amount} onChange={e=>setAmount(e.target.value)}/></label><label>طريقة العملية<select value={method} onChange={e=>setMethod(e.target.value)}><option value="cash">نقدي</option><option value="card">بطاقة</option><option value="bank_transfer">تحويل بنكي</option><option value="wallet">محفظة إلكترونية</option></select></label><button className="primary full" disabled={busy}>{busy?'جارٍ التسجيل…':'تأكيد'}</button></form></section></div>}
    {creating && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setCreating(false)}}><section className="modal" role="dialog" aria-modal="true" aria-label="إنشاء فاتورة من زيارة"><div className="modal-heading"><h2>إنشاء فاتورة من زيارة</h2><button type="button" onClick={()=>setCreating(false)}>×</button></div><form className="form-stack" onSubmit={createInvoice}><label>رقم الزيارة<input type="number" min="1" required value={newInvoice.visit_id} onChange={e=>setNewInvoice(v=>({...v,visit_id:e.target.value}))}/></label><div className="invoice-draft-heading"><b>بنود الفاتورة</b><button type="button" className="secondary" onClick={addInvoiceItem}>＋ إضافة بند</button></div><div className="invoice-draft-items">{newInvoice.items.map((item,index)=><div className="invoice-draft-item" key={item.id}><div className="invoice-draft-item-heading"><b>البند {index+1}</b>{newInvoice.items.length>1 && <button type="button" className="text-button refund-link" onClick={()=>removeInvoiceItem(item.id)} aria-label={`حذف البند ${index+1}`}>حذف البند ×</button>}</div><label>الوصف<input required value={item.description} onChange={e=>updateInvoiceItem(item.id,{description:e.target.value})}/></label><div className="form-row"><label>الكمية<input type="number" min="0.001" step="0.001" required value={item.quantity} onChange={e=>updateInvoiceItem(item.id,{quantity:e.target.value})}/></label><label>سعر الوحدة (ج.م.)<input type="number" min="0" step="0.01" required value={item.unit_price} onChange={e=>updateInvoiceItem(item.id,{unit_price:e.target.value})}/></label></div></div>)}</div><label>الخصم (ج.م.)<input type="number" min="0" max={draftSubtotal} step="0.01" value={newInvoice.discount} onChange={e=>setNewInvoice(v=>({...v,discount:e.target.value}))}/></label><div className="invoice-draft-summary"><div><span>الإجمالي قبل الخصم</span><b>{moneyLabel(draftSubtotal)}</b></div><div><span>الخصم</span><b>{moneyLabel(draftDiscount)}</b></div><div className="invoice-draft-total"><span>الإجمالي النهائي التقديري</span><strong>{moneyLabel(draftTotal)}</strong></div></div><small className="muted">جميع القيم بالجنيه المصري. المعاينة تقديرية؛ الخادم يعيد حساب الإجمالي ويتحقق من ارتباط الزيارة بالحيوان والمالك.</small><button type="submit" className="primary full" disabled={busy || !newInvoice.items.length}>إنشاء الفاتورة</button></form></section></div>}
    {message && <div className="inline-success">{message}</div>}{error && <div className="notice error">{error}</div>}
  </>;
}
