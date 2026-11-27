import { useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { InventoryBatch, InventoryItem, InventoryReceipt, InventoryUnitConversion, SupplierCreditSettlement, SupplierReturnDocument, StockMovement } from './types';

const emptyItem = {
  sku:'', name:'', category:'medication', active_ingredient:'', dosage_form:'',
  stock_unit:'علبة', reorder_level:'0', default_sale_price:'',
};
const emptyReceipt = {
  supplier:'', reference:'', item_id:'', unit_conversion_id:'', batch_number:'', expiry_date:'',
  quantity:'', unit_cost:'', paid:true, payment_method:'cash',
};

function dateLabel(value?:string|null) {
  return value ? new Date(value).toLocaleDateString('ar-EG') : 'بدون تاريخ صلاحية';
}

function statusForBatch(batch:InventoryBatch) {
  if (batch.expired) return {label:'منتهي الصلاحية',className:'inactive-pill'};
  if (!batch.expiry_date && batch.expiry_missing) return {label:'صلاحية غير مسجلة — غير متاح',className:'inactive-pill'};
  if (!batch.expiry_date) return {label:'لا يتطلب صلاحية',className:'status-pill'};
  const days = Math.ceil((new Date(batch.expiry_date+'T23:59:59').getTime()-Date.now())/86400000);
  if (days <= 30) return {label:days <= 0 ? 'ينتهي اليوم' : `ينتهي خلال ${days} يوم`,className:'status-pill'};
  return {label:'ساري',className:'active-pill'};
}

export default function InventoryPage({canCreate,canManage,canPay,canViewFinance}:{canCreate:boolean;canManage:boolean;canPay:boolean;canViewFinance:boolean}) {
  const [items,setItems] = useState<InventoryItem[]>([]);
  const [batches,setBatches] = useState<InventoryBatch[]>([]);
  const [receipts,setReceipts] = useState<InventoryReceipt[]>([]);
  const [supplierReturns,setSupplierReturns] = useState<SupplierReturnDocument[]>([]);
  const [movements,setMovements] = useState<StockMovement[]>([]);
  const [loading,setLoading] = useState(true);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [message,setMessage] = useState('');
  const [query,setQuery] = useState('');
  const [itemOpen,setItemOpen] = useState(false);
  const [editingItem,setEditingItem] = useState<number|null>(null);
  const [itemActive,setItemActive] = useState(true);
  const [showInactive,setShowInactive] = useState(false);
  const [receiptOpen,setReceiptOpen] = useState(false);
  const [receiptUnitConversions,setReceiptUnitConversions] = useState<InventoryUnitConversion[]>([]);
  const [conversionItem,setConversionItem] = useState<InventoryItem|null>(null);
  const [unitConversions,setUnitConversions] = useState<InventoryUnitConversion[]>([]);
  const [conversionDraft,setConversionDraft] = useState({unit_label:'',base_units_per_package:''});
  const [adjustmentBatch,setAdjustmentBatch] = useState<InventoryBatch|null>(null);
  const [stocktakeBatch,setStocktakeBatch] = useState<InventoryBatch|null>(null);
  const [stocktakeDraft,setStocktakeDraft] = useState({expected_quantity:'',counted_quantity:'',reason:''});
  const [supplierReturnBatch,setSupplierReturnBatch] = useState<InventoryBatch|null>(null);
  const [supplierReturnDraft,setSupplierReturnDraft] = useState({supplier:'',credit_note_number:'',quantity:'',reason:''});
  const [settlementReturn,setSettlementReturn] = useState<SupplierReturnDocument|null>(null);
  const [settlementDraft,setSettlementDraft] = useState({amount:'',method:'cash',reference:''});
  const [settlementHistory,setSettlementHistory] = useState<SupplierCreditSettlement[]>([]);
  const [settlementHistoryLoading,setSettlementHistoryLoading] = useState(false);
  const [payReceipt,setPayReceipt] = useState<InventoryReceipt|null>(null);
  const [itemDraft,setItemDraft] = useState(emptyItem);
  const [receiptDraft,setReceiptDraft] = useState({...emptyReceipt,paid:canPay});
  const [adjustmentDraft,setAdjustmentDraft] = useState({direction:'out' as 'in'|'out',quantity:'',reason:''});
  const [paymentMethod,setPaymentMethod] = useState('cash');
  const [paymentReference,setPaymentReference] = useState('');

  async function load() {
    setLoading(true); setError('');
    try {
      const [nextItems,nextBatches,nextReceipts,nextSupplierReturns,nextMovements] = await Promise.all([
        api.inventoryItems('',canManage && showInactive), api.inventoryBatches(undefined,true), api.inventoryReceipts(), api.supplierReturns(), api.stockMovements(),
      ]);
      setItems(nextItems); setBatches(nextBatches); setReceipts(nextReceipts); setSupplierReturns(nextSupplierReturns); setMovements(nextMovements);
    } catch(e) { setError((e as Error).message); }
    finally { setLoading(false); }
  }
  useEffect(()=>{ void load(); },[showInactive]);
  useEffect(()=>{
    const itemId=Number(receiptDraft.item_id);
    if(!itemId){setReceiptUnitConversions([]);return;}
    let active=true;
    api.inventoryUnitConversions(itemId,false)
      .then(rows=>{if(active)setReceiptUnitConversions(rows.filter(row=>row.is_active));})
      .catch(e=>{if(active){setReceiptUnitConversions([]);setError((e as Error).message);}});
    return ()=>{active=false;};
  },[receiptDraft.item_id]);

  const visibleItems = useMemo(()=>{
    const q=query.trim().toLocaleLowerCase();
    if(!q) return items;
    return items.filter(x=>[x.sku,x.name,x.active_ingredient||''].some(v=>v.toLocaleLowerCase().includes(q)));
  },[items,query]);
  const lowStock = items.filter(item=>item.low_stock);
  const expiring = batches.filter(batch=>{
    if(!batch.expiry_date || batch.expired || Number(batch.remaining_quantity)<=0) return false;
    const days=Math.ceil((new Date(batch.expiry_date+'T23:59:59').getTime()-Date.now())/86400000);
    return days>=0 && days<=30;
  });
  const expired = batches.filter(batch=>batch.expired && Number(batch.remaining_quantity)>0);
  const itemsWithAvailableStock = items.filter(item=>Number(item.available_quantity)>0).length;
  const selectedReceiptItem = items.find(item=>String(item.id)===receiptDraft.item_id);
  const selectedReceiptConversion = receiptUnitConversions.find(row=>String(row.id)===receiptDraft.unit_conversion_id);
  const receiptBaseFactor = Number(selectedReceiptConversion?.base_units_per_package ?? '1');
  const receiptBaseQuantityPreview = Number(receiptDraft.quantity||0) * receiptBaseFactor;
  const receiptBaseUnitCostPreview = Number(receiptDraft.unit_cost||0) / receiptBaseFactor;
  const receiptBaseQuantityValid = Number.isFinite(receiptBaseQuantityPreview)
    && Math.abs(receiptBaseQuantityPreview*1000-Math.round(receiptBaseQuantityPreview*1000))<0.000001;
  const expiryRequired = selectedReceiptItem?.category === 'medication' || selectedReceiptItem?.category === 'vaccine';

  function beginEditItem(item:InventoryItem) {
    setEditingItem(item.id);
    setItemActive(item.is_active);
    setItemDraft({
      sku:item.sku,
      name:item.name,
      category:item.category,
      active_ingredient:item.active_ingredient||'',
      dosage_form:item.dosage_form||'',
      stock_unit:item.stock_unit,
      reorder_level:item.reorder_level,
      default_sale_price:item.default_sale_price||'',
    });
    setItemOpen(true);
  }

  async function saveItem(event:FormEvent) {
    event.preventDefault(); setBusy(true); setError(''); setMessage('');
    const payload = {
      sku:itemDraft.sku.trim(), name:itemDraft.name.trim(), category:itemDraft.category,
      active_ingredient:itemDraft.active_ingredient.trim()||undefined,
      dosage_form:itemDraft.dosage_form.trim()||undefined,
      stock_unit:itemDraft.stock_unit.trim(), reorder_level:itemDraft.reorder_level,
      ...(canViewFinance ? {default_sale_price:itemDraft.default_sale_price||undefined} : {}),
    };
    try {
      if (editingItem !== null) {
        await api.updateInventoryItem(editingItem,{...payload,is_active:itemActive});
        setMessage(itemActive?'تم تحديث بيانات الصنف.':'تم إيقاف الصنف مع الاحتفاظ بسجل دفعاته وحركاته.');
      } else {
        await api.createInventoryItem(payload);
        setMessage('تم إنشاء الصنف في دليل المخزون.');
      }
      setItemOpen(false); setEditingItem(null); setItemActive(true); setItemDraft(emptyItem);
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function openUnitConversions(item:InventoryItem) {
    setConversionItem(item);
    setConversionDraft({unit_label:'',base_units_per_package:''});
    setBusy(true); setError(''); setMessage('');
    try { setUnitConversions(await api.inventoryUnitConversions(item.id,true)); }
    catch(e) { setUnitConversions([]); setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function saveUnitConversion(event:FormEvent) {
    event.preventDefault();
    if(!conversionItem) return;
    setBusy(true); setError(''); setMessage('');
    try {
      const created=await api.createInventoryUnitConversion(conversionItem.id,{
        unit_label:conversionDraft.unit_label.trim(),
        base_units_per_package:conversionDraft.base_units_per_package,
      });
      setUnitConversions(current=>[...current,created].sort((a,b)=>a.unit_label.localeCompare(b.unit_label,'ar')));
      setConversionDraft({unit_label:'',base_units_per_package:''});
      setMessage('تمت إضافة وحدة العبوة بإصدار جديد. لا تتغير الدفعات القديمة.');
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function deactivateUnitConversion(id:number) {
    setBusy(true); setError(''); setMessage('');
    try {
      const updated=await api.deactivateInventoryUnitConversion(id);
      setUnitConversions(current=>current.map(row=>row.id===id?updated:row));
      setMessage('تم إيقاف وحدة الاستلام الجديدة فقط؛ سجلات الدفعات السابقة لم تتغير.');
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function receiveBatch(event:FormEvent) {
    event.preventDefault(); setBusy(true); setError(''); setMessage('');
    try {
      const response=await api.createInventoryReceipt({
        supplier:receiptDraft.supplier.trim(), reference:receiptDraft.reference.trim()||undefined,
        paid:receiptDraft.paid, payment_method:receiptDraft.paid?receiptDraft.payment_method:undefined,
        items:[{
          inventory_item_id:Number(receiptDraft.item_id),
          ...(receiptDraft.unit_conversion_id?{unit_conversion_id:Number(receiptDraft.unit_conversion_id)}:{}),
          batch_number:receiptDraft.batch_number.trim(),
          expiry_date:receiptDraft.expiry_date||undefined, quantity:receiptDraft.quantity, unit_cost:receiptDraft.unit_cost,
        }],
      });
      setReceiptOpen(false);
      setReceiptDraft({...emptyReceipt,paid:canPay});
      setMessage(`تم استلام الدفعة ${response.receipt_code} وإضافتها للمخزون${response.status==='paid'?' وتسجيل خروج قيمتها في الخزينة.':'.'}`);
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function saveAdjustment(event:FormEvent) {
    event.preventDefault(); if(!adjustmentBatch) return; if(adjustmentBatch.expired && adjustmentDraft.direction==='in'){setError('لا يمكن إضافة كمية إلى دفعة منتهية الصلاحية.');return;} setBusy(true); setError(''); setMessage('');
    try {
      const result=await api.adjustInventoryBatch(adjustmentBatch.id,adjustmentDraft);
      setAdjustmentBatch(null); setAdjustmentDraft({direction:'out',quantity:'',reason:''});
      setMessage(`تم تسجيل التسوية. الرصيد الجديد للدفعة: ${result.remaining_quantity} ${adjustmentBatch.stock_unit}`);
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  function beginStocktake(batch:InventoryBatch) {
    setStocktakeBatch(batch);
    setStocktakeDraft({
      expected_quantity:batch.remaining_quantity,
      counted_quantity:batch.remaining_quantity,
      reason:'',
    });
  }

  async function saveStocktake(event:FormEvent) {
    event.preventDefault();
    if(!stocktakeBatch) return;
    setBusy(true); setError(''); setMessage('');
    try {
      const result=await api.stocktakeInventoryBatch(stocktakeBatch.id,stocktakeDraft);
      setStocktakeBatch(null);
      setStocktakeDraft({expected_quantity:'',counted_quantity:'',reason:''});
      const difference=Number(result.difference);
      setMessage(
        result.changed
          ? `تم اعتماد الجرد. الفرق ${difference>0?'+':''}${result.difference} ${stocktakeBatch.stock_unit}، والرصيد الجديد ${result.remaining_quantity}.${result.expired?' الدفعة منتهية وتظل مستبعدة من الصرف.':''}`
          : 'نتيجة الجرد مطابقة للرصيد المسجل؛ لم تُنشأ حركة كمية.'
      );
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }


  function beginSupplierReturn(batch:InventoryBatch) {
    setSupplierReturnBatch(batch);
    setSupplierReturnDraft({
      supplier:batch.supplier,
      credit_note_number:'',
      quantity:'',
      reason:'',
    });
  }

  async function saveSupplierReturn(event:FormEvent) {
    event.preventDefault();
    if(!supplierReturnBatch) return;
    setBusy(true); setError(''); setMessage('');
    try {
      const result=await api.createSupplierReturn({
        supplier:supplierReturnDraft.supplier.trim(),
        credit_note_number:supplierReturnDraft.credit_note_number.trim()||undefined,
        reason:supplierReturnDraft.reason.trim(),
        lines:[{batch_id:supplierReturnBatch.id,quantity:supplierReturnDraft.quantity}],
      });
      setSupplierReturnBatch(null);
      setSupplierReturnDraft({supplier:'',credit_note_number:'',quantity:'',reason:''});
      setMessage(`تم إصدار إشعار إرجاع ${result.return_code}${canViewFinance && result.total_credit ? ` بقيمة ائتمان ${result.total_credit} ج.م.` : ''} وخُصمت الكمية من الدفعة. لا تُسجل القيمة كإيراد نقدي قبل استلام المبلغ فعليًا.`);
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }


  async function beginSupplierCreditSettlement(document:SupplierReturnDocument) {
    setSettlementReturn(document);
    setSettlementDraft({
      amount:document.outstanding_credit||'',
      method:'cash',
      reference:document.credit_note_number||'',
    });
    setSettlementHistory([]);
    if (canViewFinance) {
      setSettlementHistoryLoading(true);
      try {
        setSettlementHistory(await api.supplierCreditSettlements(document.id));
      } catch(e) {
        setError((e as Error).message);
      } finally {
        setSettlementHistoryLoading(false);
      }
    }
  }

  async function saveSupplierCreditSettlement(event:FormEvent) {
    event.preventDefault();
    if(!settlementReturn) return;
    setBusy(true); setError(''); setMessage('');
    try {
      const result=await api.settleSupplierCredit(settlementReturn.id,{
        amount:settlementDraft.amount,
        method:settlementDraft.method,
        reference:settlementDraft.reference.trim()||undefined,
      });
      setSettlementReturn(null);
      setSettlementDraft({amount:'',method:'cash',reference:''});
      setMessage(
        canViewFinance
          ? (result.outstanding_credit==='0.00'
              ? `تم تحصيل إشعار الدائن بالكامل. إجمالي التحصيل ${result.settled_amount} ج.م.`
              : `تم تسجيل تحصيل جزئي ${result.amount_received} ج.م.؛ المتبقي ${result.outstanding_credit} ج.م.`)
          : 'تم تسجيل التحصيل بنجاح.'
      );
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function settleReceipt(event:FormEvent) {
    event.preventDefault(); if(!payReceipt) return; setBusy(true); setError(''); setMessage('');
    try {
      await api.payInventoryReceipt(payReceipt.id,paymentMethod,paymentReference.trim()||undefined);
      setPayReceipt(null); setPaymentMethod('cash'); setPaymentReference('');
      setMessage('تم سداد فاتورة استلام المخزون وربطها بدفتر الخزينة.');
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  useEffect(()=>{
    if(!itemOpen&&!receiptOpen&&!adjustmentBatch&&!stocktakeBatch&&!supplierReturnBatch&&!settlementReturn&&!payReceipt) return;
    const handle=(event:KeyboardEvent)=>{if(event.key==='Escape'&&!busy){setItemOpen(false);setReceiptOpen(false);setAdjustmentBatch(null);setStocktakeBatch(null);setSupplierReturnBatch(null);setSettlementReturn(null);setPayReceipt(null);}};
    window.addEventListener('keydown',handle);
    return ()=>window.removeEventListener('keydown',handle);
  },[itemOpen,receiptOpen,adjustmentBatch,stocktakeBatch,supplierReturnBatch,settlementReturn,payReceipt,busy]);

  const categoryLabel=(value:string)=>({
    medication:'دواء',vaccine:'لقاح',consumable:'مستهلك طبي',equipment:'معدات',
  }[value]||value);
  const movementLabel=(value:string)=>({
    receipt:'استلام مخزون',prescription:'صرف بوصفة',vaccination:'صرف لقاح',adjustment:'تسوية مخزون',
  }[value]||value);

  return <>
    {error && <div className="notice error" role="alert">{error}</div>}
    {message && <div className="inline-success" role="status">{message}</div>}
    <div className="page-heading inventory-heading">
      <div><p className="eyebrow">MEDICINE & SUPPLY CONTROL</p><h1>المخزون والدفعات</h1><p className="muted">تتبع الكميات والدفعات والصلاحية، مع صرف FEFO وربط مشتريات المخزون بالخزينة.</p></div>
      <div className="heading-actions">
        <button type="button" className="secondary" onClick={()=>void load()} disabled={loading}>{loading?'جارٍ التحديث…':'تحديث المخزون ↻'}</button>
        {canCreate && <button type="button" className="secondary" onClick={()=>{setEditingItem(null);setItemActive(true);setItemDraft(emptyItem);setItemOpen(true);}}>＋ صنف جديد</button>}
        {canCreate && <button type="button" className="primary" onClick={()=>setReceiptOpen(true)}>＋ استلام دفعة</button>}
      </div>
    </div>

    <div className="stats-grid inventory-summary">
      <div className="stat-card"><span>أصناف المخزون</span><strong>{items.length}</strong><small>الأصناف النشطة</small></div>
      <div className="stat-card"><span>الأصناف تحت حد الطلب</span><strong className={lowStock.length?'danger-text':''}>{lowStock.length}</strong><small>حسب حد إعادة الطلب لكل صنف</small></div>
      <div className="stat-card"><span>دفعات قريبة الانتهاء</span><strong>{expiring.length}</strong><small>خلال 30 يومًا</small></div>
      <div className="stat-card"><span>دفعات منتهية وبها رصيد</span><strong className={expired.length?'danger-text':''}>{expired.length}</strong><small>مستبعدة من الصرف التلقائي</small></div>
      <div className="stat-card"><span>أصناف متاحة للصرف</span><strong>{itemsWithAvailableStock}</strong><small>عدد الأصناف التي لديها كمية غير منتهية الصلاحية</small></div>
    </div>

    {lowStock.length>0 && <section className="panel"><div className="panel-heading"><div><h2>تنبيه إعادة الطلب</h2><p className="muted">الأصناف التي وصلت إلى حد إعادة الطلب أو انخفضت عنه.</p></div></div>
      <div className="inventory-alert-list">{lowStock.map(item=><div className="inventory-alert-row" key={item.id}><div><b>{item.name}</b><small>{item.sku} · حد الطلب {item.reorder_level} {item.stock_unit}</small></div><strong>{item.available_quantity} {item.stock_unit}</strong></div>)}</div>
    </section>}

    <section className="panel">
      <div className="panel-heading"><div><h2>دليل الأصناف</h2><p className="muted">{visibleItems.length} صنف ظاهر</p></div><div className="inventory-search"><input value={query} onChange={e=>setQuery(e.target.value)} placeholder="ابحث بالاسم أو SKU أو المادة الفعالة…"/>{canManage && <label className="inventory-checkbox"><input type="checkbox" checked={showInactive} onChange={e=>setShowInactive(e.target.checked)}/> عرض الأصناف الموقوفة</label>}</div></div>
      {loading ? <div className="timeline-loading"><span className="loading-spinner"/> جاري تحميل المخزون…</div> :
      visibleItems.length===0 ? <div className="empty-state compact"><p>لا توجد أصناف مطابقة. أضف صنفًا جديدًا أو غيّر البحث.</p></div> :
      <div className="table-wrap"><table><thead><tr><th>الصنف</th><th>التصنيف</th><th>الوحدة</th><th>إجمالي المخزون</th><th>المتاح للصرف</th><th>منتهي</th><th>صلاحية غير مسجلة</th><th>حد الطلب</th><th>الحالة</th>{canManage && <th>إدارة</th>}</tr></thead><tbody>
        {visibleItems.map(item=><tr key={item.id}><td><b>{item.name}</b><small className="block-sub">{item.sku}{item.active_ingredient?' · '+item.active_ingredient:''}</small></td><td>{categoryLabel(item.category)}</td><td>{item.stock_unit}</td><td>{item.on_hand}</td><td className="online-text">{item.available_quantity}</td><td className={Number(item.expired_quantity)>0?'danger-text':''}>{item.expired_quantity}</td><td className={Number(item.unverified_quantity)>0?'danger-text':''}>{item.unverified_quantity}</td><td>{item.reorder_level}</td><td>{!item.is_active?<span className="inactive-pill">موقوف</span>:item.low_stock?<span className="inactive-pill">أقل من الحد</span>:<span className="active-pill">مستقر</span>}</td>{canManage && <td><button type="button" className="text-button" onClick={()=>beginEditItem(item)}>تعديل</button><button type="button" className="text-button" onClick={()=>void openUnitConversions(item)}>وحدات العبوة</button></td>}</tr>)}
      </tbody></table></div>}
    </section>

    <section className="panel">
      <div className="panel-heading"><div><h2>دفعات المخزون والصلاحية</h2><p className="muted">الدفعات المنتهية لا تُستخدم في الصرف التلقائي.</p></div></div>
      {batches.length===0 ? <div className="empty-state compact"><p>لا توجد دفعات مستلمة حتى الآن.</p></div> :
      <div className="table-wrap"><table><thead><tr><th>الصنف</th><th>رقم الدفعة</th><th>الصلاحية</th><th>المستلم</th><th>المتبقي</th>{canViewFinance && <th>تكلفة الوحدة</th>}<th>المورد</th><th>إجراء</th></tr></thead><tbody>
        {batches.map(batch=>{const state=statusForBatch(batch);return <tr key={batch.id}><td>{batch.item_name}<small className="block-sub">{batch.sku}</small><small className="block-sub">استلام: {batch.receipt_quantity} {batch.receipt_unit_label} × {batch.base_units_per_receipt_unit} = {batch.received_quantity} {batch.stock_unit}</small></td><td><span className="code-pill">{batch.batch_number}</span></td><td><span className={state.className}>{state.label}</span><small className="block-sub">{dateLabel(batch.expiry_date)}</small></td><td>{batch.received_quantity}</td><td>{batch.remaining_quantity} {batch.stock_unit}</td>{canViewFinance && <td>{Number(batch.unit_cost||0).toLocaleString('ar-EG',{minimumFractionDigits:2,maximumFractionDigits:8})} ج.م.</td>}<td>{batch.supplier}</td><td>{canManage && <><button type="button" className="text-button" onClick={()=>{setAdjustmentBatch(batch);setAdjustmentDraft({direction:'out',quantity:'',reason:''});}}>تسوية الكمية</button><button type="button" className="text-button" onClick={()=>beginStocktake(batch)}>جرد فعلي</button><button type="button" className="text-button" onClick={()=>beginSupplierReturn(batch)} disabled={Number(batch.remaining_quantity)<=0}>إرجاع للمورد</button></>}</td></tr>})}
      </tbody></table></div>}
    </section>

    <section className="panel">
      <div className="panel-heading"><div><h2>فواتير استلام المخزون</h2><p className="muted">المشتريات غير المسددة لا تظهر كخروج نقدي حتى تسجيل السداد.</p></div></div>
      {receipts.length===0 ? <div className="empty-state compact"><p>لا توجد فواتير استلام.</p></div> :
      <div className="table-wrap"><table><thead><tr><th>رقم الاستلام</th><th>المورد</th><th>المرجع</th><th>التاريخ</th>{canViewFinance && <th>القيمة</th>}<th>الحالة</th><th>الإجراء</th></tr></thead><tbody>
        {receipts.map(receipt=><tr key={receipt.id}><td><span className="code-pill">{receipt.receipt_code}</span></td><td>{receipt.supplier}</td><td>{receipt.reference||'—'}</td><td>{dateLabel(receipt.received_at)}</td>{canViewFinance && <td>{receipt.total_cost} ج.م.</td>}<td>{receipt.status==='paid'?<span className="active-pill">مسدد</span>:<span className="status-pill">غير مسدد</span>}</td><td>{receipt.status==='unpaid'&&canPay&&<button type="button" className="text-button" onClick={()=>setPayReceipt(receipt)}>تسجيل السداد</button>}</td></tr>)}
      </tbody></table></div>}
    </section>

    <section className="panel">
      <div className="panel-heading"><div><h2>مرتجعات الموردين وإشعارات الدائن</h2><p className="muted">كل مرتجع يخصم رصيد الدفعة ويُسجل حركة مخزون وإشعار ائتمان تقديري حسب تكلفة الشراء.</p></div></div>
      {supplierReturns.length===0 ? <div className="empty-state compact"><p>لا توجد مرتجعات للموردين.</p></div> :
      <div className="table-wrap"><table><thead><tr><th>رقم المرتجع</th><th>المورد</th><th>إشعار الدائن</th><th>السبب</th>{canViewFinance && <><th>قيمة الائتمان</th><th>تم تحصيله</th><th>المتبقي</th></>}<th>التاريخ</th><th>الحالة</th><th>إجراء مالي</th></tr></thead><tbody>
        {supplierReturns.map(document=><tr key={document.id}>
          <td><span className="code-pill">{document.return_code}</span></td>
          <td>{document.supplier}</td>
          <td>{document.credit_note_number||'—'}</td>
          <td>{document.reason}</td>
          {canViewFinance && <><td>{document.total_credit} ج.م.</td><td className="online-text">{document.settled_amount} ج.م.</td><td>{document.outstanding_credit} ج.م.</td></>}
          <td>{dateLabel(document.created_at)}</td>
          <td><span className={document.status==='settled'?'active-pill':'status-pill'}>{document.status==='settled'?'تم التحصيل بالكامل':document.status==='partially_settled'?'تحصيل جزئي':'بانتظار التحصيل'}</span></td>
          <td className="heading-actions">
            {canPay && (canViewFinance ? Number(document.outstanding_credit)>0 : document.status!=='settled') && <button type="button" className="text-button" onClick={()=>{void beginSupplierCreditSettlement(document)}}>تسجيل تحصيل</button>}
            {canViewFinance && <button type="button" className="text-button" onClick={()=>{void beginSupplierCreditSettlement(document)}}>سجل التحصيل</button>}
            {!canPay&&!canViewFinance ? '—' : null}
            {canPay&&!canViewFinance&&document.status==='settled' ? 'مكتمل' : null}
          </td>
        </tr>)}
      </tbody></table></div>}
      <small className="muted">قيمة الائتمان تقديرية وفق تكلفة الدفعة المسجلة. إصدار الإشعار لا يضيف مبلغًا إلى الخزينة؛ يُسجل التحصيل النقدي فقط عند استلامه فعليًا.</small>
    </section>

    <section className="panel">
      <div className="panel-heading"><div><h2>آخر حركات المخزون</h2><p className="muted">سجل الاستلام والصرف والتسويات مع مصدر الحركة.</p></div></div>
      {movements.length===0 ? <div className="empty-state compact"><p>لا توجد حركات مخزون بعد.</p></div> :
      <div className="table-wrap"><table><thead><tr><th>التاريخ</th><th>رقم الحركة</th><th>الصنف</th><th>الدفعة</th><th>نوع الحركة</th><th>الكمية</th><th>البيان</th><th>المستخدم</th></tr></thead><tbody>
        {movements.slice(0,80).map(movement=><tr key={movement.id}><td>{new Date(movement.occurred_at).toLocaleString('ar-EG')}</td><td><span className="code-pill">{movement.movement_code}</span></td><td>{movement.item_name}</td><td>{movement.batch_number}</td><td>{movementLabel(movement.source_type)}</td><td className={movement.direction==='in'?'online-text':'danger-text'}>{movement.direction==='in'?'+':'−'}{movement.quantity}</td><td>{movement.reason}</td><td>{movement.created_by_name}</td></tr>)}
      </tbody></table></div>}
    </section>

    {itemOpen && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setItemOpen(false)}}><section className="modal inventory-modal" role="dialog" aria-modal="true" aria-label={editingItem!==null?'تعديل صنف المخزون':'إضافة صنف للمخزون'}>
      <div className="modal-heading"><h2>{editingItem!==null?'تعديل بيانات الصنف':'إضافة صنف للمخزون'}</h2><button type="button" onClick={()=>setItemOpen(false)} disabled={busy}>×</button></div>
      <form className="form-stack" onSubmit={saveItem}>
        <div className="form-row"><label>SKU / كود الصنف<input required minLength={2} maxLength={48} value={itemDraft.sku} onChange={e=>setItemDraft(v=>({...v,sku:e.target.value.toUpperCase()}))}/></label><label>اسم الصنف<input required minLength={2} maxLength={180} value={itemDraft.name} onChange={e=>setItemDraft(v=>({...v,name:e.target.value}))}/></label></div>
        <div className="form-row"><label>التصنيف<select disabled={editingItem!==null&&batches.some(batch=>batch.item_id===editingItem)} value={itemDraft.category} onChange={e=>setItemDraft(v=>({...v,category:e.target.value}))}><option value="medication">دواء</option><option value="vaccine">لقاح</option><option value="consumable">مستهلك طبي</option><option value="equipment">معدات</option></select></label><label>وحدة المخزون<input required maxLength={40} readOnly={editingItem!==null&&batches.some(batch=>batch.item_id===editingItem)} value={itemDraft.stock_unit} onChange={e=>setItemDraft(v=>({...v,stock_unit:e.target.value}))} placeholder="قرص / كبسولة / زجاجة"/></label></div>
        <label>المادة الفعالة (اختياري)<input value={itemDraft.active_ingredient} onChange={e=>setItemDraft(v=>({...v,active_ingredient:e.target.value}))}/></label>
        <div className="form-row"><label>الشكل الدوائي<input value={itemDraft.dosage_form} onChange={e=>setItemDraft(v=>({...v,dosage_form:e.target.value}))} placeholder="قرص / شراب / حقن"/></label><label>حد إعادة الطلب<input type="number" min="0" step="0.001" value={itemDraft.reorder_level} onChange={e=>setItemDraft(v=>({...v,reorder_level:e.target.value}))}/></label></div>
        {canViewFinance && <label>سعر البيع الافتراضي (ج.م. - اختياري)<input type="number" min="0" step="0.01" value={itemDraft.default_sale_price} onChange={e=>setItemDraft(v=>({...v,default_sale_price:e.target.value}))}/><small className="muted">للعرض المرجعي فقط حاليًا؛ لن يضاف تلقائيًا إلى الفاتورة.</small></label>}
        {editingItem!==null && <label className="inventory-checkbox"><input type="checkbox" checked={itemActive} onChange={e=>setItemActive(e.target.checked)}/> الصنف نشط ومتاح لاستلام وصرف دفعات جديدة</label>}
        {editingItem!==null && batches.some(batch=>batch.item_id===editingItem) && <small className="muted">لا يمكن تغيير التصنيف أو وحدة القياس بعد وجود سجل دفعات؛ للحفاظ على صحة كميات وحركات المخزون التاريخية.</small>}
        <button type="submit" className="primary full" disabled={busy}>{busy?'جارٍ الحفظ…':editingItem!==null?'حفظ التعديلات':'حفظ الصنف'}</button>
      </form>
    </section></div>}

    {conversionItem && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setConversionItem(null)}}><section className="modal inventory-modal" role="dialog" aria-modal="true" aria-label="إدارة وحدات العبوة">
      <div className="modal-heading"><div><h2>وحدات استلام {conversionItem.name}</h2><p className="muted">وحدة الرصيد الأساسية: {conversionItem.stock_unit}</p></div><button type="button" onClick={()=>setConversionItem(null)} disabled={busy}>×</button></div>
      <p className="muted">كل وحدة هنا تُحوّل كمية الشراء إلى وحدة المخزون الأساسية. مثال: علبة = 10 كبسولات. لا يمكن تعديل معامل تحويل استُخدم؛ أوقفه وأنشئ إصدارًا جديدًا.</p>
      {unitConversions.length>0 && <div className="table-wrap"><table><thead><tr><th>اسم وحدة الشراء</th><th>المعامل</th><th>الإصدار</th><th>الحالة</th><th>إجراء</th></tr></thead><tbody>
        {unitConversions.map(row=><tr key={row.id}><td>{row.unit_label}</td><td>1 = {row.base_units_per_package} {conversionItem.stock_unit}</td><td>v{row.version}</td><td>{row.is_active?<span className="active-pill">نشطة</span>:<span className="inactive-pill">موقوفة</span>}</td><td>{row.is_active&&<button type="button" className="text-button" disabled={busy} onClick={()=>void deactivateUnitConversion(row.id)}>إيقاف</button>}</td></tr>)}
      </tbody></table></div>}
      <form className="form-stack" onSubmit={saveUnitConversion}>
        <h3>إضافة وحدة شراء</h3>
        <label>اسم الوحدة (مثال: علبة / شريط)<input required minLength={1} maxLength={80} value={conversionDraft.unit_label} onChange={e=>setConversionDraft(v=>({...v,unit_label:e.target.value}))}/></label>
        <label>عدد وحدات المخزون الأساسية داخل الوحدة<input required type="number" min="0.000001" step="0.000001" max="999999" value={conversionDraft.base_units_per_package} onChange={e=>setConversionDraft(v=>({...v,base_units_per_package:e.target.value}))}/><small className="muted">مثال: إذا كانت العلبة تحتوي 10 كبسولات، اكتب 10.000000.</small></label>
        <button type="submit" className="primary full" disabled={busy||!conversionDraft.unit_label.trim()||Number(conversionDraft.base_units_per_package)<=0}>{busy?'جارٍ الحفظ…':'حفظ وحدة الشراء'}</button>
      </form>
    </section></div>}

    {receiptOpen && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setReceiptOpen(false)}}><section className="modal inventory-modal" role="dialog" aria-modal="true" aria-label="استلام دفعة مخزون">
      <div className="modal-heading"><h2>استلام دفعة مخزون</h2><button type="button" onClick={()=>setReceiptOpen(false)} disabled={busy}>×</button></div>
      <form className="form-stack" onSubmit={receiveBatch}>
        <label>المورد<input required minLength={2} maxLength={180} value={receiptDraft.supplier} onChange={e=>setReceiptDraft(v=>({...v,supplier:e.target.value}))}/></label>
        <label>الصنف<select required value={receiptDraft.item_id} onChange={e=>setReceiptDraft(v=>({...v,item_id:e.target.value,unit_conversion_id:''}))}><option value="">اختر صنفًا</option>{items.filter(x=>x.is_active).map(item=><option key={item.id} value={item.id}>{item.sku} — {item.name} ({item.stock_unit})</option>)}</select></label>
        <label>وحدة الشراء<select disabled={!receiptDraft.item_id} value={receiptDraft.unit_conversion_id} onChange={e=>setReceiptDraft(v=>({...v,unit_conversion_id:e.target.value}))}><option value="">الوحدة الأساسية: {selectedReceiptItem?.stock_unit||'اختر الصنف'}</option>{receiptUnitConversions.map(row=><option key={row.id} value={row.id}>{row.unit_label} — كل 1 = {row.base_units_per_package} {selectedReceiptItem?.stock_unit}</option>)}</select><small className="muted">الرصيد والحركات تظل دائمًا بوحدة المخزون الأساسية.</small></label>
        <div className="form-row"><label>رقم التشغيلة / الدفعة<input required maxLength={100} value={receiptDraft.batch_number} onChange={e=>setReceiptDraft(v=>({...v,batch_number:e.target.value}))}/></label><label>تاريخ الانتهاء<input type="date" required={Boolean(expiryRequired)} value={receiptDraft.expiry_date} onChange={e=>setReceiptDraft(v=>({...v,expiry_date:e.target.value}))}/><small className="muted">{expiryRequired?'إلزامي للأدوية واللقاحات.':'اختياري لهذا التصنيف.'}</small></label></div>
        <div className="form-row"><label>{selectedReceiptConversion?'عدد وحدات الشراء':'الكمية المستلمة'}<input required type="number" min="0.001" step="0.001" value={receiptDraft.quantity} onChange={e=>setReceiptDraft(v=>({...v,quantity:e.target.value}))}/></label><label>تكلفة {selectedReceiptConversion?selectedReceiptConversion.unit_label:'الوحدة'} (ج.م.)<input required type="number" min="0" step="0.01" value={receiptDraft.unit_cost} onChange={e=>setReceiptDraft(v=>({...v,unit_cost:e.target.value}))}/></label></div>
        {selectedReceiptItem && receiptDraft.quantity && <small className={receiptBaseQuantityValid?'muted':'danger-text'}>معاينة التحويل: {receiptDraft.quantity} {selectedReceiptConversion?.unit_label||selectedReceiptItem.stock_unit} = {Number.isFinite(receiptBaseQuantityPreview)?receiptBaseQuantityPreview.toFixed(6):'—'} {selectedReceiptItem.stock_unit}. تكلفة الوحدة الأساسية التقريبية: {Number.isFinite(receiptBaseUnitCostPreview)?receiptBaseUnitCostPreview.toFixed(8):'—'} ج.م. الحساب النهائي يتم بدقة داخل الخادم.</small>}
        {selectedReceiptItem && !receiptBaseQuantityValid && receiptDraft.quantity && <small className="danger-text">الناتج لا يطابق دقة المخزون 0.001؛ غيّر الكمية أو معامل التحويل قبل الحفظ.</small>}
        <label>رقم فاتورة المورد / المرجع<input maxLength={120} value={receiptDraft.reference} onChange={e=>setReceiptDraft(v=>({...v,reference:e.target.value}))}/></label>
        <label className="inventory-checkbox"><input type="checkbox" checked={receiptDraft.paid} disabled={!canPay} onChange={e=>setReceiptDraft(v=>({...v,paid:e.target.checked}))}/> تم سداد قيمة الاستلام الآن</label>
        {receiptDraft.paid && <label>طريقة الدفع<select value={receiptDraft.payment_method} onChange={e=>setReceiptDraft(v=>({...v,payment_method:e.target.value}))}><option value="cash">نقدي</option><option value="card">بطاقة</option><option value="bank_transfer">تحويل بنكي</option><option value="wallet">محفظة إلكترونية</option></select></label>}
        {!canPay && <small className="muted">لا تملك صلاحية finance.create؛ سيتم تسجيل الاستلام كفاتورة غير مسددة.</small>}
        <small className="muted">يسمح النموذج الحالي باستلام دفعة واحدة في كل عملية. يمكن استلام الكمية على دفعات متكررة لنفس رقم التشغيلة. يلزم تاريخ الانتهاء للأدوية واللقاحات.</small>
        <button type="submit" className="primary full" disabled={busy||!receiptDraft.item_id||!receiptBaseQuantityValid}>{busy?'جارٍ التسجيل…':'تأكيد الاستلام وإضافة الكمية'}</button>
      </form>
    </section></div>}

    {stocktakeBatch && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setStocktakeBatch(null)}}><section className="modal" role="dialog" aria-modal="true" aria-label="جرد فعلي لدفعة المخزون">
      <div className="modal-heading"><h2>جرد فعلي للدفعة</h2><button type="button" onClick={()=>setStocktakeBatch(null)} disabled={busy}>×</button></div>
      <p className="muted">{stocktakeBatch.item_name} · {stocktakeBatch.batch_number} · وحدة القياس {stocktakeBatch.stock_unit}</p>
      <form className="form-stack" onSubmit={saveStocktake}>
        <label>الرصيد المسجل وقت فتح الجرد<input value={stocktakeDraft.expected_quantity} readOnly/></label>
        <label>الكمية الفعلية بعد العد<input required type="number" min="0" max="999999999.999" step="0.001" value={stocktakeDraft.counted_quantity} onChange={e=>setStocktakeDraft(v=>({...v,counted_quantity:e.target.value}))}/></label>
        <label>سبب الجرد / ملاحظات الفارق<input required minLength={3} maxLength={480} value={stocktakeDraft.reason} onChange={e=>setStocktakeDraft(v=>({...v,reason:e.target.value}))} placeholder="مثال: العد الفعلي بعد مراجعة الرف"/></label>
        <small className="muted">لن يُعتمد الجرد إذا تغيّر رصيد الدفعة بعد فتح النموذج؛ حدّث الجدول وأعد العد. كل فرق يُسجل كحركة تسوية مستقلة مع المستخدم والسبب.</small>
        {stocktakeBatch.expired && <small className="danger-text">هذه الدفعة منتهية الصلاحية. الجرد يثبت الكمية الموجودة فعليًا فقط ولا يجعلها صالحة للصرف.</small>}
        <button type="submit" className="primary full" disabled={busy||stocktakeDraft.counted_quantity===''||stocktakeDraft.reason.trim().length<3}>{busy?'جارٍ اعتماد الجرد…':'اعتماد نتيجة الجرد'}</button>
      </form>
    </section></div>}

    {adjustmentBatch && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setAdjustmentBatch(null)}}><section className="modal" role="dialog" aria-modal="true" aria-label="تسوية دفعة مخزون">
      <div className="modal-heading"><h2>تسوية كمية الدفعة</h2><button type="button" onClick={()=>setAdjustmentBatch(null)} disabled={busy}>×</button></div>
      <p className="muted">{adjustmentBatch.item_name} · {adjustmentBatch.batch_number} · المتبقي {adjustmentBatch.remaining_quantity} {adjustmentBatch.stock_unit}</p>
      <form className="form-stack" onSubmit={saveAdjustment}>
        <label>نوع التسوية<select value={adjustmentDraft.direction} onChange={e=>setAdjustmentDraft(v=>({...v,direction:adjustmentBatch?.expired?'out':e.target.value as 'in'|'out'}))}><option value="out">نقص / هالك / فرق جرد</option><option value="in" disabled={adjustmentBatch.expired}>زيادة / تصحيح جرد</option></select></label>
        <label>الكمية<input required type="number" min="0.001" step="0.001" value={adjustmentDraft.quantity} onChange={e=>setAdjustmentDraft(v=>({...v,quantity:e.target.value}))}/></label>
        <label>سبب التسوية<input required minLength={3} maxLength={500} value={adjustmentDraft.reason} onChange={e=>setAdjustmentDraft(v=>({...v,reason:e.target.value}))}/></label>
        <small className="muted">التسوية تُسجل كحركة جديدة ولا تعدّل الحركات السابقة. لا يمكن إعادة إضافة كمية إلى دفعة منتهية.</small>
        <button type="submit" className="primary full" disabled={busy}>{busy?'جارٍ التسجيل…':'تأكيد التسوية'}</button>
      </form>
    </section></div>}

    {supplierReturnBatch && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setSupplierReturnBatch(null)}}><section className="modal inventory-modal" role="dialog" aria-modal="true" aria-label="إرجاع مخزون إلى المورد">
      <div className="modal-heading"><h2>إرجاع دفعة إلى المورد</h2><button type="button" onClick={()=>setSupplierReturnBatch(null)} disabled={busy}>×</button></div>
      <p className="muted">{supplierReturnBatch.item_name} · {supplierReturnBatch.batch_number} · المتاح للإرجاع {supplierReturnBatch.remaining_quantity} {supplierReturnBatch.stock_unit}{canViewFinance && supplierReturnBatch.unit_cost ? ` · تكلفة الوحدة ${supplierReturnBatch.unit_cost} ج.م.` : ''}</p>
      <form className="form-stack" onSubmit={saveSupplierReturn}>
        <label>المورد<input required minLength={2} maxLength={180} value={supplierReturnDraft.supplier} onChange={e=>setSupplierReturnDraft(v=>({...v,supplier:e.target.value}))}/><small className="muted">يجب أن يطابق المورد الذي استُلمت منه هذه الدفعة.</small></label>
        <label>رقم إشعار الدائن من المورد (اختياري)<input maxLength={120} value={supplierReturnDraft.credit_note_number} onChange={e=>setSupplierReturnDraft(v=>({...v,credit_note_number:e.target.value}))}/></label>
        <label>الكمية المرتجعة<input required type="number" min="0.001" max={supplierReturnBatch.remaining_quantity} step="0.001" value={supplierReturnDraft.quantity} onChange={e=>setSupplierReturnDraft(v=>({...v,quantity:e.target.value}))}/></label>
        <label>سبب الإرجاع<input required minLength={3} maxLength={480} value={supplierReturnDraft.reason} onChange={e=>setSupplierReturnDraft(v=>({...v,reason:e.target.value}))} placeholder="مثال: عبوات تالفة / مرتجع متفق عليه"/></label>
        <small className="muted">قيمة إشعار الدائن تُحسب من تكلفة الشراء المخزنة للدفعة، ويُحفظ المرتجع وحركة الخروج وسجل التدقيق في معاملة واحدة. لا يُسجل المبلغ كتحصيل نقدي.</small>
        <button type="submit" className="primary full" disabled={busy||!supplierReturnDraft.quantity||supplierReturnDraft.reason.trim().length<3}>{busy?'جارٍ تسجيل المرتجع…':'تأكيد الإرجاع وإصدار إشعار الدائن'}</button>
      </form>
    </section></div>}

    {settlementReturn && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setSettlementReturn(null)}}><section className="modal inventory-modal" role="dialog" aria-modal="true" aria-label={canPay ? "تحصيل إشعار دائن من مورد" : "سجل تحصيلات إشعار المورد"}>
      <div className="modal-heading"><h2>{canPay ? "تحصيل إشعار دائن من المورد" : "سجل تحصيلات إشعار المورد"}</h2><button type="button" onClick={()=>setSettlementReturn(null)} disabled={busy}>×</button></div>
      <p className="muted">{settlementReturn.return_code} · {settlementReturn.supplier}</p>
      {canViewFinance && <div className="notice warning">قيمة الإشعار: {settlementReturn.total_credit} ج.م. · المحصّل سابقًا: {settlementReturn.settled_amount} ج.م. · الرصيد المتبقي: {settlementReturn.outstanding_credit} ج.م.</div>}
      {canViewFinance && <section className="panel compact-panel supplier-settlement-history">
        <div className="panel-heading"><div><h3>سجل التحصيلات</h3><p className="muted">كل دفعة مستلمة ومثبتة في دفتر الخزينة.</p></div></div>
        {settlementHistoryLoading ? <div className="timeline-loading">جارٍ تحميل سجل التحصيل…</div> :
          settlementHistory.length===0 ? <div className="empty-state compact"><p>لم يُسجل تحصيل سابق لهذا الإشعار.</p></div> :
          <div className="table-wrap"><table><thead><tr><th>تاريخ الاستلام</th><th>المبلغ</th><th>طريقة الاستلام</th><th>المرجع</th><th>المستخدم</th></tr></thead><tbody>
            {settlementHistory.map(row=><tr key={row.id}>
              <td>{new Date(row.received_at).toLocaleString('ar-EG')}</td>
              <td className="online-text">{row.amount} ج.م.</td>
              <td>{{cash:'نقدي',card:'بطاقة',bank_transfer:'تحويل بنكي',wallet:'محفظة إلكترونية'}[row.method]||row.method}</td>
              <td>{row.reference||'—'}</td>
              <td>{row.created_by_name||'—'}</td>
            </tr>)}
          </tbody></table></div>
        }
      </section>}
      {canPay && (canViewFinance ? Number(settlementReturn.outstanding_credit)>0 : settlementReturn.status!=='settled') ? <form className="form-stack" onSubmit={saveSupplierCreditSettlement}>
        <label>المبلغ المستلم الآن (ج.م.)<input required type="number" min="0.01" max={canViewFinance ? settlementReturn.outstanding_credit : undefined} step="0.01" value={settlementDraft.amount} onChange={e=>setSettlementDraft(v=>({...v,amount:e.target.value}))}/></label>
        <label>طريقة الاستلام<select value={settlementDraft.method} onChange={e=>setSettlementDraft(v=>({...v,method:e.target.value}))}><option value="cash">نقدي</option><option value="card">بطاقة</option><option value="bank_transfer">تحويل بنكي</option><option value="wallet">محفظة إلكترونية</option></select></label>
        <label>مرجع التحصيل / رقم التحويل<input maxLength={120} value={settlementDraft.reference} onChange={e=>setSettlementDraft(v=>({...v,reference:e.target.value}))}/></label>
        <small className="muted">يُسجل المبلغ كإيراد في دفتر الخزينة عند تأكيد الاستلام فقط. يدعم النظام التحصيل الجزئي، ويرفض تجاوز قيمة إشعار الدائن.</small>
        <button type="submit" className="primary full" disabled={busy||!settlementDraft.amount||Number(settlementDraft.amount)<=0||(canViewFinance && Number(settlementDraft.amount)>Number(settlementReturn.outstanding_credit))}>{busy?'جارٍ تسجيل التحصيل…':'تأكيد استلام المبلغ وإضافته للخزينة'}</button>
      </form> : <p className="muted">عرض فقط. لا تملك صلاحية تسجيل تحصيل مالي لهذا الإشعار.</p>}
    </section></div>}

    {payReceipt && <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setPayReceipt(null)}}><section className="modal" role="dialog" aria-modal="true" aria-label="سداد فاتورة المورد">
      <div className="modal-heading"><h2>سداد فاتورة استلام</h2><button type="button" onClick={()=>setPayReceipt(null)} disabled={busy}>×</button></div>
      <p className="muted">{payReceipt.receipt_code} · {payReceipt.supplier}{canViewFinance && payReceipt.total_cost ? ` · ${payReceipt.total_cost} ج.م.` : ''}</p>
      <form className="form-stack" onSubmit={settleReceipt}>
        <label>طريقة الدفع<select value={paymentMethod} onChange={e=>setPaymentMethod(e.target.value)}><option value="cash">نقدي</option><option value="card">بطاقة</option><option value="bank_transfer">تحويل بنكي</option><option value="wallet">محفظة إلكترونية</option></select></label>
        <label>رقم التحويل / المرجع (اختياري)<input maxLength={120} value={paymentReference} onChange={e=>setPaymentReference(e.target.value)}/></label>
        <small className="muted">سيُنشأ خروج مالي واحد في دفتر الخزينة ولا يمكن تسجيل السداد مرة ثانية.</small>
        <button type="submit" className="primary full" disabled={busy}>{busy?'جارٍ السداد…':'تأكيد السداد'}</button>
      </form>
    </section></div>}
  </>;
}
