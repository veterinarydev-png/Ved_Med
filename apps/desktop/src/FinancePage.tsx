import { useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { CashbookSnapshot, ClinicProfile, InventoryItem, InventoryUnitConversion, Invoice, InvoiceDetail } from './types';

type EntryMode = 'payment' | 'refund' | null;
type StockReturnCondition = 'unopened_intact'|'opened_or_damaged'|'temperature_excursion'|'expired';
type StockReturnDisposition = 'restock'|'quarantine'|'discard';
type StockAllocation = NonNullable<InvoiceDetail['items'][number]['stock_allocations']>[number];
type StockReturnTarget = {invoiceItemId:number;description:string;allocation:StockAllocation};
type InvoiceDraftItem = {id:string;description:string;quantity:string;unit_price:string;inventory_item_id?:number;unit_conversion_id?:number};
type InvoiceDraft = {visit_id:string;items:InvoiceDraftItem[];discount:string;idempotency_key:string};

function emptyInvoiceDraft():InvoiceDraft {
  return {visit_id:'',items:[{id:'item-1',description:'كشف / خدمة',quantity:'1',unit_price:''}],discount:'0',idempotency_key:crypto.randomUUID()};
}

export default function FinancePage({ canCreate, canPay, canRefund, canPrint, canCreateExpense, canSetOpeningBalance, canViewInventory, canManageInventory, clinicProfile }: {canCreate:boolean; canPay:boolean; canRefund:boolean; canPrint:boolean; canCreateExpense:boolean; canSetOpeningBalance:boolean; canViewInventory:boolean; canManageInventory:boolean; clinicProfile:ClinicProfile}) {
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [cashbook, setCashbook] = useState<CashbookSnapshot | null>(null);
  const [cashbookLoading, setCashbookLoading] = useState(true);
  const [expenseOpen, setExpenseOpen] = useState(false);
  const [expenseDraft, setExpenseDraft] = useState({category:'rent',description:'',amount:'',method:'cash',vendor:'',reference:'',notes:''});
  const [openingOpen, setOpeningOpen] = useState(false);
  const [openingDraft, setOpeningDraft] = useState({amount:'',direction:'income' as 'income'|'expense'});
  const [selected, setSelected] = useState<Invoice | null>(null);
  const [details, setDetails] = useState<InvoiceDetail | null>(null);
  const [stockReturnTarget,setStockReturnTarget] = useState<StockReturnTarget|null>(null);
  const [stockReturnDraft,setStockReturnDraft] = useState<{quantity:string;reason:string;condition:StockReturnCondition;disposition:StockReturnDisposition}>({quantity:'',reason:'',condition:'unopened_intact',disposition:'restock'});
  const [entryMode, setEntryMode] = useState<EntryMode>(null);
  const [amount, setAmount] = useState('');
  const [method, setMethod] = useState('cash');
  const [creating, setCreating] = useState(false);
  const [newInvoice, setNewInvoice] = useState<InvoiceDraft>(emptyInvoiceDraft);
  const [inventoryItems, setInventoryItems] = useState<InventoryItem[]>([]);
  const [inventoryLoading, setInventoryLoading] = useState(false);
  const [inventoryError, setInventoryError] = useState('');
  const [inventoryConversions, setInventoryConversions] = useState<Record<number,InventoryUnitConversion[]>>({});
  const [inventoryConversionLoading, setInventoryConversionLoading] = useState<Record<number,boolean>>({});
  const [inventoryConversionErrors, setInventoryConversionErrors] = useState<Record<number,string>>({});
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  useEffect(() => {
    if (!creating && !details && !stockReturnTarget && !(selected && entryMode)) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || busy) return;
      if (creating) setCreating(false);
      else if (stockReturnTarget) setStockReturnTarget(null);
      else if (selected && entryMode) { setSelected(null); setEntryMode(null); }
      else setDetails(null);
    };
    window.addEventListener('keydown',handleKeyDown);
    return () => window.removeEventListener('keydown',handleKeyDown);
  },[creating,details,stockReturnTarget,selected,entryMode,busy]);

  async function load() { setLoading(true); setError(''); try { setInvoices(await api.invoices()); } catch(e) { setError((e as Error).message); } finally { setLoading(false); } }
  async function loadCashbook() { setCashbookLoading(true); try { setCashbook(await api.cashbook()); } catch(e) { setError((e as Error).message); } finally { setCashbookLoading(false); } }
  async function refreshFinancialData() { await Promise.all([load(), loadCashbook()]); }
  useEffect(() => { void refreshFinancialData(); }, []);
  useEffect(() => {
    if (!creating || !canViewInventory) return;
    let active = true;
    setInventoryLoading(true);
    setInventoryError('');
    setInventoryItems([]);
    api.inventoryItems('', false)
      .then(items => { if (active) setInventoryItems(items); })
      .catch(e => { if (active) setInventoryError((e as Error).message); })
      .finally(() => { if (active) setInventoryLoading(false); });
    return () => { active = false; };
  }, [creating, canViewInventory]);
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
  function updateInvoiceItem(id:string,patch:Partial<InvoiceDraftItem>) {
    setNewInvoice(current => ({...current,items:current.items.map(item => item.id===id ? {...item,...patch} : item)}));
  }
  async function loadInventoryConversions(inventoryItemId:number) {
    if (inventoryConversions[inventoryItemId] !== undefined || inventoryConversionLoading[inventoryItemId]) return;
    setInventoryConversionLoading(current => ({...current,[inventoryItemId]:true}));
    setInventoryConversionErrors(current => ({...current,[inventoryItemId]:''}));
    try {
      const conversions = await api.inventoryUnitConversions(inventoryItemId,false);
      setInventoryConversions(current => ({...current,[inventoryItemId]:conversions}));
    } catch(e) {
      setInventoryConversionErrors(current => ({...current,[inventoryItemId]:(e as Error).message}));
    } finally {
      setInventoryConversionLoading(current => ({...current,[inventoryItemId]:false}));
    }
  }
  function selectInventoryItem(id:string, inventoryItemId:string) {
    if (!inventoryItemId) {
      updateInvoiceItem(id,{inventory_item_id:undefined,unit_conversion_id:undefined});
      return;
    }
    const catalogItem = inventoryItems.find(item => item.id === Number(inventoryItemId));
    if (!catalogItem) return;
    updateInvoiceItem(id,{
      inventory_item_id:catalogItem.id,
      unit_conversion_id:undefined,
      description:catalogItem.name,
      unit_price:catalogItem.default_sale_price ?? '',
    });
    void loadInventoryConversions(catalogItem.id);
  }
  function selectInvoiceSaleUnit(id:string, inventoryItemId:number, conversionId:string) {
    const catalogItem = inventoryItems.find(item => item.id === inventoryItemId);
    if (!catalogItem) return;
    const conversion = conversionId
      ? inventoryConversions[inventoryItemId]?.find(row => row.id === Number(conversionId))
      : undefined;
    if (conversionId && !conversion) return;
    const factor = conversion ? Number(conversion.base_units_per_package) : 1;
    const baseUnitPrice = catalogItem.default_sale_price == null ? null : Number(catalogItem.default_sale_price);
    const saleUnitPrice = baseUnitPrice == null || !Number.isFinite(baseUnitPrice)
      ? ''
      : (baseUnitPrice * factor).toFixed(2);
    updateInvoiceItem(id,{
      unit_conversion_id:conversion?.id,
      description:conversion ? `${catalogItem.name} (${conversion.unit_label})` : catalogItem.name,
      unit_price:saleUnitPrice,
    });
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
      setSelected(null); setEntryMode(null); setAmount(''); setMessage(entryMode === 'payment' ? 'تم تسجيل الدفعة وتحديث دفتر الخزينة.' : 'تم تسجيل الاسترداد وتحديث دفتر الخزينة.'); await refreshFinancialData();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function createInvoice(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(''); setMessage('');
    try {
      const items = newInvoice.items.map(item => ({
        description:item.description.trim(),quantity:item.quantity,unit_price:item.unit_price,
        ...(item.inventory_item_id ? {inventory_item_id:item.inventory_item_id} : {}),
        ...(item.unit_conversion_id ? {unit_conversion_id:item.unit_conversion_id} : {}),
      }));
      if (!items.length || items.some(item => !item.description || !item.quantity || !item.unit_price)) throw new Error('أكمل وصف وكمية وسعر كل بند قبل إنشاء الفاتورة.');
      await api.createInvoice({
        visit_id:Number(newInvoice.visit_id), items, discount:String(draftDiscount),
        idempotency_key:newInvoice.idempotency_key,
      });
      setCreating(false); setNewInvoice(emptyInvoiceDraft()); setMessage('تم إنشاء الفاتورة.'); await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function createExpense(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(''); setMessage('');
    try {
      await api.createExpense({
        category: expenseDraft.category, description: expenseDraft.description.trim(),
        amount: expenseDraft.amount, method: expenseDraft.method,
        vendor: expenseDraft.vendor.trim() || undefined,
        reference: expenseDraft.reference.trim() || undefined,
        notes: expenseDraft.notes.trim() || undefined,
      });
      setExpenseOpen(false);
      setExpenseDraft({category:'rent',description:'',amount:'',method:'cash',vendor:'',reference:'',notes:''});
      setMessage('تم تسجيل المصروف وترحيله إلى دفتر الخزينة.');
      await refreshFinancialData();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function saveOpeningBalance(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(''); setMessage('');
    try {
      await api.setOpeningBalance(openingDraft.amount, openingDraft.direction);
      setOpeningOpen(false);
      setOpeningDraft({amount:'',direction:'income'});
      setMessage('تم تسجيل الرصيد الافتتاحي. لا يمكن استبداله أو حذفه؛ التصحيح يكون بقيد تسوية موثق.');
      await loadCashbook();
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

  function beginStockReturn(invoiceItemId:number,description:string,allocation:StockAllocation) {
    if (!canManageInventory || Number(allocation.returnable_quantity)<=0) return;
    setError('');
    setMessage('');
    setStockReturnDraft({
      quantity:allocation.returnable_quantity,
      reason:'إرجاع عميل من فاتورة',
      condition:'unopened_intact',
      disposition:'restock',
    });
    setStockReturnTarget({invoiceItemId,description,allocation});
  }

  async function recordStockReturn(event:FormEvent) {
    event.preventDefault();
    if (!details || !stockReturnTarget || !canManageInventory) return;
    const quantity=Number(stockReturnDraft.quantity);
    const remaining=Number(stockReturnTarget.allocation.returnable_quantity);
    if (!Number.isFinite(quantity) || quantity<=0 || quantity>remaining) {
      setError('الكمية يجب أن تكون أكبر من صفر ولا تتجاوز المتاح للإرجاع ('+remaining+').');
      return;
    }
    if (stockReturnDraft.disposition==='restock' && stockReturnDraft.condition!=='unopened_intact') {
      setError('لا يمكن إعادة الصنف للمخزون القابل للبيع إلا إذا كان مغلقًا وسليمًا.');
      return;
    }
    setBusy(true); setError(''); setMessage('');
    try {
      const result=await api.createInvoiceStockReturn(details.id,{
        idempotency_key:crypto.randomUUID(),
        reason:stockReturnDraft.reason.trim(),
        lines:[{
          invoice_item_id:stockReturnTarget.invoiceItemId,
          source_movement_id:stockReturnTarget.allocation.movement_id,
          quantity:String(stockReturnDraft.quantity),
          condition:stockReturnDraft.condition,
          disposition:stockReturnDraft.disposition,
        }],
      });
      setMessage('تم تسجيل مرتجع المخزون '+result.return_code+'. لم يتم إنشاء استرداد مالي تلقائي.');
      setStockReturnTarget(null);
      setStockReturnDraft({quantity:'',reason:'',condition:'unopened_intact',disposition:'restock'});
      const [freshDetails]=await Promise.all([api.invoiceDetail(details.id),load()]);
      setDetails(freshDetails);
    } catch(e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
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
  const categoryLabel = (category:string) => ({
    rent:'إيجار',utilities:'مرافق',salaries:'رواتب',medicines:'أدوية ومستلزمات',equipment:'أجهزة ومعدات',
    maintenance:'صيانة',marketing:'تسويق',transport:'نقل ومواصلات',taxes:'ضرائب ورسوم',other:'أخرى',
    invoice_payment:'تحصيل فاتورة',invoice_refund:'استرداد فاتورة',supplier_refund:'استرداد من مورد',opening_balance:'رصيد افتتاحي'
  }[category] || category);
  return <>
    <section className="panel cashbook-panel">
      <div className="panel-heading">
        <div><h2>دفتر حركة الخزينة</h2><p className="muted">كل دفعة أو استرداد أو مصروف يُسجّل هنا تلقائيًا. العملة: جنيه مصري.</p></div>
        <div className="heading-actions">
          {canSetOpeningBalance && !cashbook?.summary.opening_balance_set && <button type="button" className="secondary" onClick={()=>setOpeningOpen(true)} disabled={busy}>＋ رصيد افتتاحي</button>}
          {canCreateExpense && <button type="button" className="primary" onClick={()=>setExpenseOpen(true)} disabled={busy}>＋ تسجيل مصروف</button>}
          <button type="button" className="secondary" onClick={()=>void loadCashbook()} disabled={cashbookLoading}>تحديث الدفتر ↻</button>
        </div>
      </div>
      {!cashbook && cashbookLoading ? <div className="timeline-loading"><span className="loading-spinner"/> جاري تحميل دفتر الخزينة…</div> : !cashbook ? <div className="notice error" role="alert">تعذر تحميل دفتر الخزينة. تحقق من اتصال الخادم ثم أعد المحاولة. <button type="button" className="text-button" onClick={()=>void loadCashbook()} disabled={cashbookLoading}>إعادة المحاولة</button></div> : <>
        <div className="stats-grid cashbook-summary">
          <div className="stat-card"><span>الرصيد الافتتاحي</span><strong>{moneyLabel(cashbook.summary.opening_balance)}</strong><small>يُسجل مرة واحدة ولا يُحسب كإيراد</small></div>
          <div className="stat-card"><span>إجمالي المقبوضات</span><strong className="online-text">{moneyLabel(cashbook.summary.total_income)}</strong><small>كل الإيرادات المسجلة في الدفتر، بما فيها تحصيلات الموردين</small></div>
          <div className="stat-card"><span>إجمالي المصروفات</span><strong>{moneyLabel(cashbook.summary.total_expenses)}</strong><small>يشمل المصروفات والاستردادات</small></div>
          <div className="stat-card"><span>صافي الحركة</span><strong>{moneyLabel(cashbook.summary.net_movement)}</strong><small>الحركة التشغيلية دون الرصيد الافتتاحي</small></div>
          <div className="stat-card"><span>رصيد النقدية الحالي</span><strong>{moneyLabel(cashbook.summary.cash_balance)}</strong><small>الرصيد الافتتاحي + صافي حركات النقد</small></div>
        </div>
        {!cashbook.summary.opening_balance_set && <p className="notice warning">لم يتم تسجيل رصيد افتتاحي حتى الآن. صافي النقدية المعروض هو صافي الحركات المسجلة فقط، وليس رصيدًا افتتاحيًا فعليًا.</p>}
        {cashbook.entries.length === 0 ? <div className="empty-state compact"><p>لا توجد حركات مالية في الدفتر بعد.</p></div> : <div className="table-wrap"><table><thead><tr><th>التاريخ</th><th>رقم الحركة</th><th>النوع</th><th>البيان</th><th>التصنيف</th><th>طريقة الدفع</th><th>المبلغ</th></tr></thead><tbody>{cashbook.entries.map(entry=><tr key={entry.id}><td>{new Date(entry.occurred_at).toLocaleString('ar-EG')}</td><td><span className="code-pill">{entry.entry_code}</span></td><td><span className={entry.direction==='income'?'active-pill':'status-pill'}>{entry.direction==='income'?'وارد':'منصرف'}</span></td><td>{entry.description}<small className="block-sub">{entry.created_by_name || 'مستخدم غير متاح'}{entry.reference ? ' · '+entry.reference : ''}</small></td><td>{categoryLabel(entry.category)}</td><td>{methodLabel(entry.method)}</td><td className={entry.direction==='income'?'online-text':'danger-text'}>{entry.direction==='expense'?'−':'+'}{moneyLabel(entry.amount)}</td></tr>)}</tbody></table></div>}
        {cashbook.summary.entries_count > cashbook.entries.length && <small className="muted">يُعرض أحدث {cashbook.entries.length} حركة من إجمالي {cashbook.summary.entries_count} حركة. التقارير الإجمالية تشمل جميع الحركات المطابقة.</small>}
      </>}
    </section>
    <div className="stats-grid finance-stats"><div className="stat-card"><span>إجمالي الفواتير</span><strong>{moneyLabel(total)}</strong><small>{invoices.length} فاتورة</small></div><div className="stat-card"><span>المبالغ المحصلة</span><strong className="online-text">{moneyLabel(paid)}</strong><small>صافي المقبوضات بعد الاسترداد</small></div><div className="stat-card"><span>المبالغ المستحقة</span><strong>{moneyLabel(outstanding)}</strong><small>المتبقي على العملاء</small></div></div>
    <section className="panel"><div className="panel-heading"><div><h2>الفواتير والمدفوعات</h2><p className="muted">هذه البيانات لا تظهر إلا لمن يملك صلاحية finance.view.</p></div><div className="heading-actions">{canCreate && <button type="button" className="primary" onClick={()=>setCreating(true)} disabled={busy}>＋ إنشاء فاتورة</button>}<button type="button" className="secondary" onClick={() => void load()} disabled={loading}>{loading ? "جارٍ التحديث…" : "تحديث ↻"}</button></div></div>
      {loading ? <div className="timeline-loading"><span className="loading-spinner"/> جاري تحميل الفواتير…</div> : invoices.length===0 ? <div className="empty-state compact"><div className="empty-icon">🧾</div><p>لا توجد فواتير مسجلة حتى الآن.</p>{canCreate && <button type="button" className="secondary" onClick={()=>setCreating(true)}>إنشاء أول فاتورة</button>}</div> : <div className="table-wrap"><table><thead><tr><th>رقم الفاتورة</th><th>المالك / الحيوان</th><th>الإجمالي</th><th>المدفوع</th><th>المتبقي</th><th>الحالة</th><th>الإجراء</th></tr></thead><tbody>{invoices.map(i=><tr key={i.id}><td><span className="code-pill">{i.invoice_code}</span><small className="block-sub">{i.visit_code}</small></td><td>{i.owner_name} / {i.pet_name}</td><td>{moneyLabel(i.total,i.currency)}</td><td>{moneyLabel(i.paid,i.currency)}</td><td>{moneyLabel(i.outstanding,i.currency)}</td><td><span className={i.status==='paid'?'active-pill':'status-pill'}>{statusLabel(i.status)}</span></td><td><div className="table-actions"><button type="button" className="text-button" disabled={detailLoading || busy} onClick={() => void openDetails(i)}>{detailLoading ? "جارٍ التحميل…" : "تفاصيل"}</button>{canPay && Number(i.outstanding)>0 && <button type="button" className="text-button" disabled={busy} onClick={()=>{setSelected(i);setEntryMode('payment');setAmount(i.outstanding);}}>دفعة</button>}{canRefund && Number(i.paid)>0 && <button type="button" className="text-button refund-link" disabled={busy} onClick={()=>{setSelected(i);setEntryMode('refund');setAmount(i.paid);}}>استرداد</button>}</div></td></tr>)}</tbody></table></div>}
    </section>
    {details && <div className="modal-backdrop invoice-detail-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setDetails(null)}}><section className="modal invoice-detail-modal" role="dialog" aria-modal="true" aria-label={`تفاصيل الفاتورة ${details.invoice_code}`}><div className="modal-heading no-print"><h2>تفاصيل الفاتورة — {details.invoice_code}</h2><div className="heading-actions">{canPrint && <button type="button" className="primary" onClick={() => void printDetails()}>طباعة الإيصال / PDF</button>}<button type="button" onClick={()=>setDetails(null)}>×</button></div></div><div className="invoice-print-area" dir="rtl"><div className="invoice-print-brand"><strong>{details.clinic_name}</strong><span>فاتورة / إيصال مالي</span></div><div className="invoice-clinic-contact">{details.clinic_phone && <span>الهاتف: {details.clinic_phone}</span>}{details.clinic_email && <span>البريد: {details.clinic_email}</span>}{details.clinic_address && <span>العنوان: {details.clinic_address}</span>}{details.clinic_license_number && <span>الترخيص: {details.clinic_license_number}</span>}</div><div className="invoice-print-meta"><div><b>رقم الفاتورة</b><span>{details.invoice_code}</span></div><div><b>تاريخ الإصدار</b><span>{new Date(details.created_at).toLocaleString('ar-EG')}</span></div><div><b>رقم الزيارة</b><span>{details.visit_code}</span></div></div><div className="invoice-customer"><h3>بيانات العميل والحيوان</h3><p>المالك: <b>{details.owner_name}</b> · الهاتف: <b dir="ltr">{details.owner_phone}</b></p><p>الحيوان: <b>{details.pet_name}</b> · النوع: <b>{details.pet_species}</b></p></div><h3 className="invoice-section-title">بنود الفاتورة</h3><table className="invoice-detail-table"><thead><tr><th>الوصف</th><th>الكمية</th><th>سعر الوحدة</th><th>الإجمالي</th></tr></thead><tbody>{details.items.map(item=><tr key={item.id}><td>{item.description}
        {item.inventory_name && <small className="block-sub">صنف المخزون: {item.inventory_name}{item.inventory_unit_label ? ` · وحدة البيع: ${item.inventory_unit_label}` : ''}</small>}
        {item.stock_allocations?.length ? <div className="block-sub"><b>دفعات FEFO:</b>{item.stock_allocations.map(allocation=><div className="record-action-row" key={allocation.movement_id}><span>{allocation.batch_number} — المصروف {allocation.quantity} · المرتجع {allocation.returned_quantity} · المتاح {allocation.returnable_quantity}</span>{canManageInventory && Number(allocation.returnable_quantity)>0 && <button type="button" className="text-button no-print" disabled={busy} onClick={()=>beginStockReturn(item.id,item.description,allocation)}>تسجيل مرتجع مخزون</button>}</div>)}</div> : null}
      </td><td>{item.quantity}{item.inventory_unit_label ? ` ${item.inventory_unit_label}` : ''}</td><td>{moneyLabel(item.unit_price,details.currency)}</td><td>{moneyLabel(item.line_total,details.currency)}</td></tr>)}</tbody></table><div className="invoice-total-box"><p><span>الإجمالي قبل الخصم</span><b>{moneyLabel(details.subtotal,details.currency)}</b></p><p><span>الخصم</span><b>{moneyLabel(details.discount,details.currency)}</b></p><p className="grand-total"><span>الإجمالي النهائي</span><b>{moneyLabel(details.total,details.currency)}</b></p><p><span>صافي المدفوع</span><b>{moneyLabel(details.paid,details.currency)}</b></p><p><span>المتبقي</span><b>{moneyLabel(details.outstanding,details.currency)}</b></p></div><h3 className="invoice-section-title">سجل المدفوعات والاستردادات</h3>{details.payments.length ? <table className="invoice-detail-table"><thead><tr><th>التاريخ</th><th>العملية</th><th>الطريقة</th><th>المبلغ</th><th>المرجع</th></tr></thead><tbody>{details.payments.map(payment=><tr key={payment.id}><td>{new Date(payment.paid_at).toLocaleString('ar-EG')}</td><td>{payment.kind==='refund'?'استرداد':'دفعة'}</td><td>{methodLabel(payment.method)}</td><td>{moneyLabel(payment.amount,details.currency)}</td><td>{payment.reference || '—'}</td></tr>)}</tbody></table> : <p className="muted">لا توجد حركات مالية.</p>}<div className="invoice-print-footer">تم إصدار هذا الإيصال من نظام Vet med · العملة: جنيه مصري (ج.م.)</div></div></section></div>}
    {stockReturnTarget && details && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setStockReturnTarget(null)}}><section className="modal" role="dialog" aria-modal="true" aria-label="تسجيل مرتجع مخزون من فاتورة"><div className="modal-heading"><h2>مرتجع مخزون — {details.invoice_code}</h2><button type="button" onClick={()=>setStockReturnTarget(null)} disabled={busy}>×</button></div><p className="muted">{stockReturnTarget.description} · الدفعة {stockReturnTarget.allocation.batch_number}</p><p className="muted">المصروف: {stockReturnTarget.allocation.quantity} · سبق إرجاعه: {stockReturnTarget.allocation.returned_quantity} · المتاح: {stockReturnTarget.allocation.returnable_quantity}</p>{error && <div className="notice error" role="alert">{error}</div>}<form className="form-stack" onSubmit={recordStockReturn}><label>الكمية المرتجعة<input type="number" min="0.001" max={stockReturnTarget.allocation.returnable_quantity} step="0.001" required value={stockReturnDraft.quantity} onChange={e=>setStockReturnDraft(v=>({...v,quantity:e.target.value}))}/></label><label>سبب الإرجاع<input minLength={3} maxLength={500} required value={stockReturnDraft.reason} onChange={e=>setStockReturnDraft(v=>({...v,reason:e.target.value}))}/></label><label>حالة الصنف<select value={stockReturnDraft.condition} onChange={e=>setStockReturnDraft(v=>({...v,condition:e.target.value as StockReturnCondition,disposition:e.target.value==='unopened_intact'?'restock':'quarantine'}))}><option value="unopened_intact">مغلق وسليم</option><option value="opened_or_damaged">مفتوح أو تالف</option><option value="temperature_excursion">تعرّض لخلل في درجة الحرارة</option><option value="expired">منتهي الصلاحية</option></select></label><label>مصير الصنف<select value={stockReturnDraft.disposition} onChange={e=>setStockReturnDraft(v=>({...v,disposition:e.target.value as StockReturnDisposition}))}><option value="restock" disabled={stockReturnDraft.condition!=='unopened_intact'}>إعادته للمخزون القابل للبيع</option><option value="quarantine">حجر / عزل</option><option value="discard">إتلاف / استبعاد</option></select></label><small className="muted">لن تُضاف الكمية للمخزون القابل للبيع إلا إذا كانت مغلقة وسليمة وغير منتهية. هذا الإجراء لا يسجل ردًا ماليًا؛ استخدم الاسترداد المالي المنفصل بعد اعتماده.</small><button type="submit" className="primary full" disabled={busy}>{busy?'جارٍ التسجيل…':'تأكيد مرتجع المخزون'}</button></form></section></div>}
    {selected && entryMode && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget){setSelected(null);setEntryMode(null)}}}><section className="modal" role="dialog" aria-modal="true" aria-label={entryMode==='payment'?'تسجيل دفعة':'تسجيل استرداد'}><div className="modal-heading"><h2>{entryMode==='payment'?'تسجيل دفعة':'تسجيل استرداد'} — {selected.invoice_code}</h2><button type="button" onClick={()=>{setSelected(null);setEntryMode(null)}}>×</button></div><p className="muted">{entryMode==='payment'?'المتبقي: ':'صافي المدفوع: '}{moneyLabel(entryMode==='payment'?selected.outstanding:selected.paid,selected.currency)}</p><form className="form-stack" onSubmit={recordEntry}><label>المبلغ<input type="number" min="0.01" max={entryMode==='payment'?selected.outstanding:selected.paid} step="0.01" required value={amount} onChange={e=>setAmount(e.target.value)}/></label><label>طريقة العملية<select value={method} onChange={e=>setMethod(e.target.value)}><option value="cash">نقدي</option><option value="card">بطاقة</option><option value="bank_transfer">تحويل بنكي</option><option value="wallet">محفظة إلكترونية</option></select></label><button className="primary full" disabled={busy}>{busy?'جارٍ التسجيل…':'تأكيد'}</button></form></section></div>}
    {creating && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setCreating(false)}}><section className="modal" role="dialog" aria-modal="true" aria-label="إنشاء فاتورة من زيارة"><div className="modal-heading"><h2>إنشاء فاتورة من زيارة</h2><button type="button" onClick={()=>setCreating(false)}>×</button></div><form className="form-stack" onSubmit={createInvoice}><label>رقم الزيارة<input type="number" min="1" required value={newInvoice.visit_id} onChange={e=>setNewInvoice(v=>({...v,visit_id:e.target.value}))}/></label><div className="invoice-draft-heading"><b>بنود الفاتورة</b><button type="button" className="secondary" onClick={addInvoiceItem}>＋ إضافة بند</button></div><div className="invoice-draft-items">{newInvoice.items.map((item,index)=>{
      const catalogItem = item.inventory_item_id ? inventoryItems.find(row => row.id === item.inventory_item_id) : undefined;
      const conversions = item.inventory_item_id ? (inventoryConversions[item.inventory_item_id] || []) : [];
      const selectedConversion = item.unit_conversion_id ? conversions.find(row => row.id === item.unit_conversion_id) : undefined;
      return <div className="invoice-draft-item" key={item.id}><div className="invoice-draft-item-heading"><b>البند {index+1}</b>{newInvoice.items.length>1 && <button type="button" className="text-button refund-link" onClick={()=>removeInvoiceItem(item.id)} aria-label={`حذف البند ${index+1}`}>حذف البند ×</button>}</div>{canViewInventory && <label>اختيار صنف من المخزون (اختياري)
        <select value={item.inventory_item_id ? String(item.inventory_item_id) : ''} onChange={e=>selectInventoryItem(item.id,e.target.value)} disabled={inventoryLoading}>
          <option value="">— اختر صنفًا لنسخ الاسم والسعر —</option>
          {inventoryItems.map(catalogItem=><option key={catalogItem.id} value={catalogItem.id}>{catalogItem.name} · {catalogItem.sku} · {catalogItem.stock_unit} · {catalogItem.default_sale_price == null ? 'السعر غير محدد' : `${catalogItem.default_sale_price} ج.م. / ${catalogItem.stock_unit}`}</option>)}
        </select>
        <small className="muted">{inventoryLoading ? 'جارٍ تحميل دليل المخزون…' : inventoryError ? `تعذر تحميل الأصناف: ${inventoryError}. يمكنك إدخال البند يدويًا.` : item.inventory_item_id ? 'اختيار الصنف يربط البند بالمخزون. اختر وحدة البيع التالية؛ سيخصم الخادم مكافئ الوحدة الأساسية وفق FEFO، ويرفض الكمية غير المتاحة.' : inventoryItems.length ? 'اختيار الصنف يربط البند بالمخزون. البنود اليدوية لا تخصم كمية.' : 'لا توجد أصناف نشطة في دليل المخزون؛ يمكنك إدخال البند يدويًا.'}</small>
      </label>}
      {item.inventory_item_id && catalogItem && <label>وحدة البيع
        <select value={item.unit_conversion_id ? String(item.unit_conversion_id) : ''} onChange={e=>selectInvoiceSaleUnit(item.id,item.inventory_item_id!,e.target.value)} disabled={!!inventoryConversionLoading[item.inventory_item_id]}>
          <option value="">الوحدة الأساسية ({catalogItem.stock_unit})</option>
          {conversions.map(conversion=><option key={conversion.id} value={conversion.id}>{conversion.unit_label} = {conversion.base_units_per_package} {catalogItem.stock_unit}</option>)}
        </select>
        <small className="muted">{inventoryConversionLoading[item.inventory_item_id] ? 'جارٍ تحميل وحدات البيع…' : inventoryConversionErrors[item.inventory_item_id] ? `تعذر تحميل وحدات البيع: ${inventoryConversionErrors[item.inventory_item_id]}. يمكنك استخدام الوحدة الأساسية.` : selectedConversion ? `كل ${selectedConversion.unit_label} تخصم ${selectedConversion.base_units_per_package} ${catalogItem.stock_unit}. السعر الافتراضي محسوب من سعر الوحدة الأساسية ويمكن تعديله.` : 'الوحدة الأساسية للصنف هي المختارة. يمكنك تغييرها إلى عبوة معرفة مسبقًا.'}</small>
      </label>}
      <label>الوصف<input required value={item.description} onChange={e=>updateInvoiceItem(item.id,{description:e.target.value})}/></label><div className="form-row"><label>الكمية ({selectedConversion?.unit_label || catalogItem?.stock_unit || 'وحدة'})<input type="number" min="0.001" step="0.001" required value={item.quantity} onChange={e=>updateInvoiceItem(item.id,{quantity:e.target.value})}/></label><label>سعر الوحدة (ج.م.)<input type="number" min="0" step="0.01" required value={item.unit_price} onChange={e=>updateInvoiceItem(item.id,{unit_price:e.target.value})}/></label></div></div>;
    })}</div><label>الخصم (ج.م.)<input type="number" min="0" max={draftSubtotal} step="0.01" value={newInvoice.discount} onChange={e=>setNewInvoice(v=>({...v,discount:e.target.value}))}/></label><div className="invoice-draft-summary"><div><span>الإجمالي قبل الخصم</span><b>{moneyLabel(draftSubtotal)}</b></div><div><span>الخصم</span><b>{moneyLabel(draftDiscount)}</b></div><div className="invoice-draft-total"><span>الإجمالي النهائي التقديري</span><strong>{moneyLabel(draftTotal)}</strong></div></div><small className="muted">جميع القيم بالجنيه المصري. المعاينة تقديرية؛ الخادم يعيد حساب الإجمالي والتحويل ويتحقق من المخزون قبل ترحيل الفاتورة.</small><button type="submit" className="primary full" disabled={busy || !newInvoice.items.length}>إنشاء الفاتورة</button></form></section></div>}
    {expenseOpen && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget && !busy)setExpenseOpen(false)}}><section className="modal" role="dialog" aria-modal="true" aria-label="تسجيل مصروف"><div className="modal-heading"><h2>تسجيل مصروف جديد</h2><button type="button" onClick={()=>setExpenseOpen(false)} disabled={busy}>×</button></div><form className="form-stack" onSubmit={createExpense}>
      <label>التصنيف<select required value={expenseDraft.category} onChange={e=>setExpenseDraft(v=>({...v,category:e.target.value}))}><option value="rent">إيجار</option><option value="utilities">مرافق (كهرباء / مياه / إنترنت)</option><option value="salaries">رواتب</option><option value="medicines">أدوية ومستلزمات</option><option value="equipment">أجهزة ومعدات</option><option value="maintenance">صيانة</option><option value="marketing">تسويق</option><option value="transport">نقل ومواصلات</option><option value="taxes">ضرائب ورسوم</option><option value="other">أخرى</option></select></label>
      <label>وصف المصروف<input required minLength={2} maxLength={240} value={expenseDraft.description} onChange={e=>setExpenseDraft(v=>({...v,description:e.target.value}))} placeholder="مثال: فاتورة كهرباء شهر نوفمبر"/></label>
      <div className="form-row"><label>المبلغ (ج.م.)<input type="number" min="0.01" step="0.01" required value={expenseDraft.amount} onChange={e=>setExpenseDraft(v=>({...v,amount:e.target.value}))}/></label><label>طريقة الدفع<select value={expenseDraft.method} onChange={e=>setExpenseDraft(v=>({...v,method:e.target.value}))}><option value="cash">نقدي</option><option value="card">بطاقة</option><option value="bank_transfer">تحويل بنكي</option><option value="wallet">محفظة إلكترونية</option></select></label></div>
      <label>المورد / المستفيد (اختياري)<input maxLength={160} value={expenseDraft.vendor} onChange={e=>setExpenseDraft(v=>({...v,vendor:e.target.value}))}/></label>
      <label>رقم الإيصال / المرجع (اختياري)<input maxLength={120} value={expenseDraft.reference} onChange={e=>setExpenseDraft(v=>({...v,reference:e.target.value}))}/></label>
      <label>ملاحظات (اختياري)<textarea maxLength={5000} rows={3} value={expenseDraft.notes} onChange={e=>setExpenseDraft(v=>({...v,notes:e.target.value}))}/></label>
      <small className="muted">بعد التسجيل، لا يمكن حذف الحركة المالية من الدفتر؛ صحّح الأخطاء بقيد تسوية موثق في مرحلة التسويات.</small>
      <button type="submit" className="primary full" disabled={busy}>{busy?'جارٍ التسجيل…':'حفظ المصروف وترحيله'}</button>
    </form></section></div>}
    {openingOpen && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget && !busy)setOpeningOpen(false)}}><section className="modal" role="dialog" aria-modal="true" aria-label="تسجيل الرصيد الافتتاحي"><div className="modal-heading"><h2>الرصيد الافتتاحي للنقدية</h2><button type="button" onClick={()=>setOpeningOpen(false)} disabled={busy}>×</button></div><form className="form-stack" onSubmit={saveOpeningBalance}><label>قيمة الرصيد (ج.م.)<input type="number" min="0.01" step="0.01" required value={openingDraft.amount} onChange={e=>setOpeningDraft(v=>({...v,amount:e.target.value}))}/></label><label>طبيعة الرصيد<select value={openingDraft.direction} onChange={e=>setOpeningDraft(v=>({...v,direction:e.target.value as 'income'|'expense'}))}><option value="income">رصيد موجب / نقدية بالخزينة</option><option value="expense">رصيد سالب / عجز افتتاحي</option></select></label><small className="muted">يمكن تسجيل الرصيد الافتتاحي مرة واحدة فقط. تأكد من مطابقته للنقدية الفعلية قبل الحفظ.</small><button type="submit" className="primary full" disabled={busy}>{busy?'جارٍ الحفظ…':'تأكيد الرصيد الافتتاحي'}</button></form></section></div>}
    {message && <div className="inline-success">{message}</div>}{error && <div className="notice error">{error}</div>}
  </>;
}
