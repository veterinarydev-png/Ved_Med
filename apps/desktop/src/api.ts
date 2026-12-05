import type { ClinicProfile, Invoice, InvoiceDetail, Owner, Pet, User, Visit, StaffUser, PetMedicalReport, PatientTimelineItem, CashbookSnapshot, InventoryItem, InventoryUnitConversion, InventoryBatch, InventoryReceipt, SupplierReturnDocument, StockMovement, BackupsSnapshot, BackupVerifyResult, SupplierCreditSettlement, SyncStatusSnapshot, SyncPeersSnapshot, SyncPeerCreateResult, SyncInboxEvent } from './types';

const TOKEN_KEY = 'vetmed.access_token';
const API_BASE_KEY = 'vetmed.api_base_url';
const DEVICE_KEY = 'vetmed.device_id';
const DEFAULT_API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8765';

export function normalizeApiBase(value: string): string {
  let url: URL;
  try {
    url = new URL(value.trim());
  } catch {
    throw new Error('عنوان الخادم غير صالح. أدخل عنوانًا كاملًا يبدأ بـ https://.');
  }

  if (!['http:', 'https:'].includes(url.protocol)) {
    throw new Error('عنوان الخادم يجب أن يستخدم HTTP أو HTTPS فقط.');
  }
  if (url.username || url.password || url.search || url.hash || url.pathname !== '/') {
    throw new Error('أدخل عنوان الخادم فقط دون مسار أو بيانات دخول أو معاملات إضافية.');
  }

  const host = url.hostname.toLowerCase();
  const isLoopback = host === 'localhost' || host === '127.0.0.1' || host === '[::1]' || host === '::1';
  if (url.protocol !== 'https:' && !isLoopback) {
    throw new Error('الاتصال غير المشفر مسموح على هذا الجهاز فقط. استخدم HTTPS لخادم الشبكة أو السحابة.');
  }

  return url.origin;
}

export function getApiBase(): string {
  const stored = localStorage.getItem(API_BASE_KEY);
  try {
    return normalizeApiBase(stored || DEFAULT_API_BASE);
  } catch {
    localStorage.removeItem(API_BASE_KEY);
    return normalizeApiBase(DEFAULT_API_BASE);
  }
}

export function setApiBase(value: string): string {
  const normalized = normalizeApiBase(value);
  localStorage.setItem(API_BASE_KEY, normalized);
  return normalized;
}

function tokenStorageKey(): string {
  return `${TOKEN_KEY}:${getApiBase()}`;
}

export function getToken() {
  const scopedKey = tokenStorageKey();
  const scopedToken = sessionStorage.getItem(scopedKey);
  if (scopedToken) return scopedToken;

  // Preserve a session created by older desktop builds, but only for the
  // original default server. Never move that token to a custom endpoint.
  if (getApiBase() === normalizeApiBase(DEFAULT_API_BASE)) {
    const legacyToken = sessionStorage.getItem(TOKEN_KEY);
    if (legacyToken) {
      sessionStorage.setItem(scopedKey, legacyToken);
      sessionStorage.removeItem(TOKEN_KEY);
      return legacyToken;
    }
  }
  return null;
}
export function setToken(token: string) { sessionStorage.setItem(tokenStorageKey(), token); }
export function clearToken() {
  sessionStorage.removeItem(tokenStorageKey());
  sessionStorage.removeItem(TOKEN_KEY);
}

function deviceId() {
  let id = localStorage.getItem(DEVICE_KEY);
  if (!id) {
    id = `VETMED-${crypto.randomUUID()}`;
    localStorage.setItem(DEVICE_KEY, id);
  }
  return id;
}

export const apiBase = getApiBase();

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  headers.set('X-Device-ID', deviceId());
  const token = getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (!(init.body instanceof FormData) && init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(`${getApiBase()}${path}`, { ...init, headers });
  if (response.status === 401 && path !== '/api/auth/login') clearToken();
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      message = body.detail || message;
    } catch { /* retain HTTP status */ }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

async function download(path: string): Promise<Blob> {
  const headers = new Headers();
  headers.set('X-Device-ID', deviceId());
  const token = getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const response = await fetch(`${getApiBase()}${path}`, { headers });
  if (!response.ok) {
    let message = `Download failed (${response.status})`;
    try { const body = await response.json(); message = body.detail || message; } catch { /* keep status */ }
    throw new Error(message);
  }
  return response.blob();
}

export const api = {
  health: () => request<{status: string; service: string; version: string; storage_backend: 'local' | 'supabase'}>('/health/ready'),
  login: (username: string, password: string) => request<{access_token: string; user: User}>('/api/auth/login', { method: 'POST', body: JSON.stringify({ username, password, device_id: deviceId() }) }),
  changePassword: (body:{current_password:string;new_password:string}) => request<User>('/api/auth/change-password',{method:'POST',body:JSON.stringify(body)}),
  bootstrapStatus: () => request<{setup_required:boolean;local_setup_allowed:boolean;remote_setup_allowed:boolean;token_required:boolean}>('/api/bootstrap/status'),
  bootstrap: (body: {token?:string; username:string; full_name:string; password:string}) => request<User>('/api/bootstrap', { method: 'POST', body: JSON.stringify(body) }),
  logout: () => request<{ok: boolean}>('/api/auth/logout', { method: 'POST' }),
  me: () => request<User>('/api/auth/me'),
  publicClinic: () => request<Pick<ClinicProfile, 'name' | 'phone' | 'currency' | 'currency_locked' | 'local_first'>>('/api/public/clinic'),
  clinic: () => request<ClinicProfile>('/api/clinic'),
  updateClinic: (body: Omit<ClinicProfile, 'local_first' | 'currency_locked'>) => request<ClinicProfile>('/api/clinic', {method:'PUT', body:JSON.stringify(body)}),
  myPermissions: () => request<{is_admin: boolean; permissions: string[]}>('/api/auth/me/permissions'),
  users: () => request<StaffUser[]>('/api/users'),
  userPhoto: (id:number) => download(`/api/users/${id}/photo`),
  uploadUserPhoto: (id:number, file:File) => { const form=new FormData(); form.append('file',file); return request<{id:number;user_id:number;sha256:string;size_bytes:number;content_type:string}>(`/api/users/${id}/photo`,{method:'POST',body:form}); },
  deleteUserPhoto: (id:number) => request<{ok:boolean}>(`/api/users/${id}/photo`,{method:'DELETE'}),
  permissionCatalog: () => request<{permission_keys: string[]}>('/api/permissions/catalog'),
  userPermissions: (id: number) => request<{user_id: number; is_admin: boolean; permissions: Record<string, boolean>}>(`/api/users/${id}/permissions`),
  setUserPermissions: (id: number, permissions: Array<{permission_key: string; allowed: boolean}>) => request<{ok: boolean}>(`/api/users/${id}/permissions`, { method: 'PUT', body: JSON.stringify(permissions) }),
  createUser: (body: {username: string; full_name: string; password: string; is_admin?: boolean}) => request<StaffUser>('/api/users', { method: 'POST', body: JSON.stringify(body) }),
  disableUser: (id: number) => request<{ok: boolean}>(`/api/users/${id}/disable`, { method: 'PATCH' }),
  resetUserPassword: (id:number, new_password:string) => request<{ok:boolean;sessions_revoked:boolean}>(`/api/users/${id}/reset-password`, {method:'POST',body:JSON.stringify({new_password})}),
  logPetPrint: (id:number) => request<{ok:boolean}>(`/api/pets/${id}/print`, {method:'POST'}),
  invoices: () => request<Invoice[]>('/api/finance/invoices'),
  cashbook: () => request<CashbookSnapshot>('/api/finance/cashbook'),
  inventoryItems: (q = '', includeInactive = false) => request<InventoryItem[]>(`/api/inventory/items?q=${encodeURIComponent(q)}&include_inactive=${includeInactive}`),
  inventoryUnitConversions: (itemId:number, includeInactive = false) => request<InventoryUnitConversion[]>(`/api/inventory/items/${itemId}/unit-conversions?include_inactive=${includeInactive}`),
  createInventoryUnitConversion: (itemId:number,body:{unit_label:string;base_units_per_package:string}) => request<InventoryUnitConversion>(`/api/inventory/items/${itemId}/unit-conversions`,{method:'POST',body:JSON.stringify(body)}),
  deactivateInventoryUnitConversion: (id:number) => request<InventoryUnitConversion>(`/api/inventory/unit-conversions/${id}/deactivate`,{method:'POST'}),
  inventoryBatches: (itemId?:number, includeDepleted = false) => request<InventoryBatch[]>(`/api/inventory/batches?${itemId ? `item_id=${itemId}&` : ''}include_depleted=${includeDepleted}`),
  inventoryReceipts: () => request<InventoryReceipt[]>('/api/inventory/receipts'),
  supplierReturns: () => request<SupplierReturnDocument[]>('/api/inventory/supplier-returns'),
  createSupplierReturn: (body:{supplier:string;credit_note_number?:string;reason:string;lines:Array<{batch_id:number;quantity:string}>}) =>
    request<{id:number;return_code:string;supplier:string;credit_note_number?:string|null;reason:string;total_credit:string;currency:'EGP';status:'issued';lines:Array<{batch_id:number;sku:string;item_name:string;batch_number:string;quantity:string;unit_cost:string;credit_total:string;remaining_quantity:string;movement_code:string}>}>('/api/inventory/supplier-returns',{method:'POST',body:JSON.stringify(body)}),
  settleSupplierCredit: (id:number,body:{amount:string;method:string;reference?:string;received_at?:string}) =>
    request<{id:number;supplier_return_id:number;return_code:string;amount_received:string;settled_amount:string;outstanding_credit:string;status:'issued'|'partially_settled'|'settled';currency:'EGP';method:string;reference?:string|null;received_at:string;cashbook_entry_code:string}>(`/api/inventory/supplier-returns/${id}/settlements`,{method:'POST',body:JSON.stringify(body)}),
  supplierCreditSettlements: (id:number) =>
    request<SupplierCreditSettlement[]>(`/api/inventory/supplier-returns/${id}/settlements`),
  stockMovements: (itemId?:number) => request<StockMovement[]>(`/api/inventory/movements?${itemId ? `item_id=${itemId}` : ''}`),
  createInventoryItem: (body: {sku:string;name:string;category:string;active_ingredient?:string;dosage_form?:string;stock_unit:string;reorder_level:string;default_sale_price?:string}) =>
    request<InventoryItem>('/api/inventory/items',{method:'POST',body:JSON.stringify(body)}),
  updateInventoryItem: (id:number, body:{sku:string;name:string;category:string;active_ingredient?:string;dosage_form?:string;stock_unit:string;reorder_level:string;default_sale_price?:string;is_active:boolean}) =>
    request<{id:number;sku:string;name:string;category:string;is_active:boolean}>(`/api/inventory/items/${id}`,{method:'PUT',body:JSON.stringify(body)}),
  createInventoryReceipt: (body: {supplier:string;reference?:string;paid:boolean;payment_method?:string;items:Array<{inventory_item_id:number;unit_conversion_id?:number;batch_number:string;expiry_date?:string;quantity:string;unit_cost:string}>}) =>
    request<{id:number;receipt_code:string;status:string;total_cost:string;expense_code?:string|null;cashbook_entry_code?:string|null;batches:Array<{batch_id:number;item_id:number;batch_number:string;quantity:string}>}>('/api/inventory/receipts',{method:'POST',body:JSON.stringify(body)}),
  payInventoryReceipt: (id:number,payment_method:string,reference?:string) =>
    request<{ok:boolean;receipt_id:number;status:string;expense_code:string;cashbook_entry_code:string}>(`/api/inventory/receipts/${id}/pay`,{method:'POST',body:JSON.stringify({payment_method,reference})}),
  stocktakeInventoryBatch: (id:number,body:{expected_quantity:string;counted_quantity:string;reason:string}) =>
    request<{batch_id:number;expected_quantity:string;counted_quantity:string;difference:string;remaining_quantity:string;changed:boolean;expired:boolean;movement_code:string|null}>(`/api/inventory/batches/${id}/stocktake`,{method:'POST',body:JSON.stringify(body)}),
  adjustInventoryBatch: (id:number,body:{direction:'in'|'out';quantity:string;reason:string}) =>
    request<{id:number;batch_id:number;direction:string;quantity:string;remaining_quantity:string;movement_code:string}>(`/api/inventory/batches/${id}/adjustments`,{method:'POST',body:JSON.stringify(body)}),

  createExpense: (body: {category:string;description:string;amount:string;method:string;reference?:string;vendor?:string;notes?:string}) => request<{id:number;expense_code:string;amount:string;currency:'EGP'}>('/api/finance/expenses', {method:'POST',body:JSON.stringify(body)}),
  setOpeningBalance: (amount:string,direction:'income'|'expense') => request<{entry_id:number;entry_code:string;amount:string;currency:'EGP'}>('/api/finance/cashbook/opening-balance', {method:'POST',body:JSON.stringify({amount,direction})}),
  createInvoiceStockReturn: (id:number,body:{
    idempotency_key:string;reason:string;
    lines:Array<{
      invoice_item_id:number;source_movement_id:number;quantity:string;
      condition:'unopened_intact'|'opened_or_damaged'|'temperature_excursion'|'expired';
      disposition:'restock'|'quarantine'|'discard';
    }>;
  }) => request<{
    return_id:number;return_code:string;invoice_id:number;reason:string;created_at:string;
    duplicate_request:boolean;
    lines:Array<{id:number;invoice_item_id:number;source_movement_id:number;batch_id:number;quantity:string;condition:string;disposition:string;adjustment_id:number|null}>;
  }>(`/api/finance/invoices/${id}/stock-returns`,{method:'POST',body:JSON.stringify(body)}),
  invoiceDetail: (id:number) => request<InvoiceDetail>(`/api/finance/invoices/${id}`),
  logInvoicePrint: (id:number) => request<{ok:boolean}>(`/api/finance/invoices/${id}/print`, {method:'POST'}),
  createInvoice: (body: {visit_id:number; items:Array<{description:string;quantity:string;unit_price:string;inventory_item_id?:number;unit_conversion_id?:number}>; discount:string; idempotency_key:string}) => request<{id:number;invoice_code:string;subtotal:string;discount:string;total:string;currency:'EGP';status:string;duplicate_request?:boolean;stock_allocations?:Array<Record<string,unknown>>}>('/api/finance/invoices', { method: 'POST', body: JSON.stringify(body) }),
  addRefund: (id:number, amount:string, method:string) => request<{refund_id:number;net_paid:string;outstanding:string;status:string}>(`/api/finance/invoices/${id}/refunds`, { method:'POST', body:JSON.stringify({amount,method}) }),
  addPayment: (id: number, amount: string, method: string) => request<{payment_id: number; paid: string; outstanding: string; status: string}>(`/api/finance/invoices/${id}/payments`, { method: 'POST', body: JSON.stringify({amount, method}) }),
  owners: (q = '') => request<Owner[]>(`/api/owners?q=${encodeURIComponent(q)}`),
  createOwner: (body: {full_name: string; phone: string; email?: string; address?: string; notes?: string}) => request<Owner>('/api/owners', { method: 'POST', body: JSON.stringify(body) }),
  updateOwner: (id:number, body: {full_name: string; phone: string; email?: string; address?: string; notes?: string}) => request<Owner>(`/api/owners/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  archiveOwner: (id:number) => request<{ok:boolean}>(`/api/owners/${id}/archive`, {method:'POST'}),
  ownerPhoto: (id:number) => download(`/api/owners/${id}/photo`),
  deleteOwnerPhoto: (id:number) => request<{ok:boolean}>(`/api/owners/${id}/photo`,{method:'DELETE'}),
  uploadOwnerPhoto: (id:number, file:File) => { const form=new FormData(); form.append('file',file); return request<{id:number;sha256:string;size_bytes:number;content_type:string}>(`/api/owners/${id}/photo`,{method:'POST',body:form}); },
  owner: (id: number) => request<{owner: Owner; pet_count: number; pets: Pet[]}>(`/api/owners/${id}`),
  createPet: (ownerId: number, body: {name: string; species: string; breed?: string; sex?: string; date_of_birth?:string; color?:string; distinguishing_marks?:string; microchip_id?:string; reproductive_status?:string}) => request<Pet>(`/api/owners/${ownerId}/pets`, { method: 'POST', body: JSON.stringify(body) }),
  updatePet: (id:number, body: {name:string; species:string; breed?:string; sex?:string; date_of_birth?:string; color?:string; distinguishing_marks?:string; microchip_id?:string; reproductive_status?:string}) => request<Pet>(`/api/pets/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  archivePet: (id:number) => request<{ok:boolean}>(`/api/pets/${id}/archive`, {method:'POST'}),
  petPhoto: (id:number) => download(`/api/pets/${id}/photo`),
  deletePetPhoto: (id:number) => request<{ok:boolean}>(`/api/pets/${id}/photo`,{method:'DELETE'}),
  uploadPetPhoto: (id:number, file:File) => { const form=new FormData(); form.append('file',file); return request<{id:number;sha256:string;size_bytes:number;content_type:string}>(`/api/pets/${id}/photo`,{method:'POST',body:form}); },
  pet: (id: number) => request<{pet: Pet; owner: Owner}>(`/api/pets/${id}`),
  visits: (id: number) => request<Visit[]>(`/api/pets/${id}/visits`),
  petMedicalReport: (id: number) => request<PetMedicalReport>(`/api/pets/${id}/medical-report`),
  petTimeline: (id:number) => request<PatientTimelineItem[]>(`/api/pets/${id}/timeline`),
  createVisit: (id: number, body: {chief_complaint: string; history?: string; subjective?: string; objective?: string; assessment?: string; plan?: string}) => request<Visit>(`/api/pets/${id}/visits`, { method: 'POST', body: JSON.stringify(body) }),
  updateMedicalHistory: (id:number, body:Record<string, unknown>) => request<{pet_id:number;medical_history:Record<string,unknown>}>(`/api/pets/${id}/medical-history`, {method:'PUT',body:JSON.stringify(body)}),
  addVital: (visitId:number, body:Record<string,unknown>) => request<{id:number}>(`/api/visits/${visitId}/vitals`, {method:'POST',body:JSON.stringify(body)}),
  addDiagnosis: (visitId:number, body:{name:string;status:string;notes?:string}) => request<{id:number}>(`/api/visits/${visitId}/diagnoses`, {method:'POST',body:JSON.stringify(body)}),
  addPrescription: (visitId:number, body:Record<string,unknown>) => request<{id:number}>(`/api/visits/${visitId}/prescriptions`, {method:'POST',body:JSON.stringify(body)}),
  addVaccination: (petId:number, body:Record<string,unknown>) => request<{id:number}>(`/api/pets/${petId}/vaccinations`, {method:'POST',body:JSON.stringify(body)}),
  addDiagnosticTest: (visitId:number, body:Record<string,unknown>) => request<{id:number}>(`/api/visits/${visitId}/diagnostic-tests`, {method:'POST',body:JSON.stringify(body)}),
  addProcedure: (visitId:number, body:Record<string,unknown>) => request<{id:number}>(`/api/visits/${visitId}/procedures`, {method:'POST',body:JSON.stringify(body)}),
  addAnesthesiaRecord: (visitId:number, body:Record<string,unknown>) => request<{id:number}>(`/api/visits/${visitId}/anesthesia`, {method:'POST',body:JSON.stringify(body)}),
  addAnesthesiaObservation: (recordId:number, body:Record<string,unknown>) => request<{id:number}>(`/api/anesthesia/${recordId}/observations`, {method:'POST',body:JSON.stringify(body)}),
  updateAnesthesiaRecord: (recordId:number, body:Record<string,unknown>) => request<{ok:boolean}>(`/api/anesthesia/${recordId}`, {method:'PUT',body:JSON.stringify(body)}),
  deleteAnesthesiaRecord: (recordId:number) => request<{ok:boolean}>(`/api/anesthesia/${recordId}`, {method:'DELETE'}),
  updateAnesthesiaObservation: (id:number, body:Record<string,unknown>) => request<{ok:boolean;observation_id:number}>(`/api/anesthesia-observations/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  deleteAnesthesiaObservation: (id:number) => request<{ok:boolean}>(`/api/anesthesia-observations/${id}`, {method:'DELETE'}),
  addFollowUp: (petId:number, body:Record<string,unknown>) => request<{id:number}>(`/api/pets/${petId}/followups`, {method:'POST',body:JSON.stringify(body)}),
  addHospitalization: (petId:number, body:Record<string,unknown>) => request<{id:number}>(`/api/pets/${petId}/hospitalizations`, {method:'POST',body:JSON.stringify(body)}),
  dischargeHospitalization: (id:number, discharge_notes?:string) => request<{ok:boolean;status:string;discharged_at:string}>(`/api/hospitalizations/${id}/discharge`, {method:'POST',body:JSON.stringify({discharge_notes})}),
  downloadAttachment: (id:number) => download(`/api/attachments/${id}/download`),
  deleteAttachment: (id:number) => request<{ok:boolean}>(`/api/attachments/${id}`,{method:'DELETE'}),
  updateVisit: (id:number, body:Record<string,unknown>) => request<{ok:boolean}>(`/api/visits/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  deleteVisit: (id:number) => request<{ok:boolean}>(`/api/visits/${id}`, {method:'DELETE'}),
  updateVital: (id:number, body:Record<string,unknown>) => request<{ok:boolean}>(`/api/vitals/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  deleteVital: (id:number) => request<{ok:boolean}>(`/api/vitals/${id}`, {method:'DELETE'}),
  updateDiagnosis: (id:number, body:Record<string,unknown>) => request<{ok:boolean}>(`/api/diagnoses/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  deleteDiagnosis: (id:number) => request<{ok:boolean}>(`/api/diagnoses/${id}`, {method:'DELETE'}),
  updatePrescription: (id:number, body:Record<string,unknown>) => request<{ok:boolean}>(`/api/prescriptions/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  deletePrescription: (id:number) => request<{ok:boolean}>(`/api/prescriptions/${id}`, {method:'DELETE'}),
  updateDiagnosticTest: (id:number, body:Record<string,unknown>) => request<{ok:boolean}>(`/api/diagnostic-tests/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  deleteDiagnosticTest: (id:number) => request<{ok:boolean}>(`/api/diagnostic-tests/${id}`, {method:'DELETE'}),
  updateProcedure: (id:number, body:Record<string,unknown>) => request<{ok:boolean}>(`/api/procedures/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  deleteProcedure: (id:number) => request<{ok:boolean}>(`/api/procedures/${id}`, {method:'DELETE'}),
  updateVaccination: (id:number, body:Record<string,unknown>) => request<{ok:boolean}>(`/api/vaccinations/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  deleteVaccination: (id:number) => request<{ok:boolean}>(`/api/vaccinations/${id}`, {method:'DELETE'}),
  updateFollowUp: (id:number, body:Record<string,unknown>) => request<{ok:boolean}>(`/api/followups/${id}`, {method:'PUT',body:JSON.stringify(body)}),
  deleteFollowUp: (id:number) => request<{ok:boolean}>(`/api/followups/${id}`, {method:'DELETE'}),
  uploadAttachment: (petId:number, file:File, visitId?:number) => { const form = new FormData(); form.append('file',file); if (visitId) form.append('visit_id',String(visitId)); return request<{id:number;original_name:string;size_bytes:number;sha256:string}>(`/api/pets/${petId}/attachments`,{method:'POST',body:form}); },
  audit: () => request<Array<Record<string, unknown>>>('/api/audit/events?limit=100'),
  auditSince: (afterId:number) => request<Array<Record<string, unknown>>>(`/api/audit/events?after_id=${encodeURIComponent(String(afterId))}&limit=100`),
  watchAudit: async (
    afterId: number,
    onEvent: (event: Record<string, unknown>) => void,
    signal: AbortSignal,
    onConnected?: () => void,
  ) => {
    const headers = new Headers({ Accept: 'text/event-stream' });
    headers.set('X-Device-ID', deviceId());
    const token = getToken();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const response = await fetch(
      `${getApiBase()}/api/audit/stream?after_id=${encodeURIComponent(String(afterId))}`,
      { headers, signal },
    );
    if (response.status === 401) clearToken();
    if (!response.ok) {
      let message = `Activity stream failed (${response.status})`;
      try {
        const body = await response.json();
        message = body.detail || message;
      } catch { /* retain status */ }
      throw new Error(message);
    }
    if (!response.body) throw new Error('Activity stream is not supported by this client');
    onConnected?.();

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) return;
        buffer += decoder.decode(value, { stream: true });
        let boundary = buffer.indexOf('\n\n');
        while (boundary >= 0) {
          const frame = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          const data = frame.split(/\r?\n/)
            .filter(line => line.startsWith('data:'))
            .map(line => line.slice(5).trim())
            .join('\n');
          if (data) {
            try { onEvent(JSON.parse(data) as Record<string, unknown>); }
            catch { /* ignore malformed frames and keep the stream alive */ }
          }
          boundary = buffer.indexOf('\n\n');
        }
      }
    } finally {
      reader.releaseLock();
    }
  },
  verifyAudit: () => request<{valid:boolean;first_invalid_event_id:number|null}>('/api/audit/verify'),
  syncStatus: () => request<SyncStatusSnapshot>('/api/sync/status'),
  syncPeers: () => request<SyncPeersSnapshot>('/api/sync/peers'),
  createSyncPeer: (body:{peer_node_uid:string;display_name:string;allow_push:boolean;allow_pull:boolean}) => request<SyncPeerCreateResult>('/api/sync/peers',{method:'POST',body:JSON.stringify(body)}),
  configureSyncPeerConnection: (peerNodeUid:string, body:{remote_base_url:string;outbound_token:string}) => request<{peer_node_uid:string;remote_base_url:string;connection_configured:boolean;credential_storage:string;transport_status:string}>(`/api/sync/peers/${encodeURIComponent(peerNodeUid)}/connection`,{method:'PUT',body:JSON.stringify(body)}),
  clearSyncPeerConnection: (peerNodeUid:string) => request<{ok:boolean;connection_configured:boolean}>(`/api/sync/peers/${encodeURIComponent(peerNodeUid)}/connection`,{method:'DELETE'}),
  setSyncPeerTransport: (peerNodeUid:string, enabled:boolean) => request<{peer_node_uid:string;transport_enabled:boolean;status:string}>(('/api/sync/peers/' + encodeURIComponent(peerNodeUid) + '/transport'),{method:'PUT',body:JSON.stringify({enabled})}),
  rotateSyncPeerToken: (peerNodeUid:string) => request<{peer_node_uid:string;token:string;token_display:'shown_once'}>(`/api/sync/peers/${encodeURIComponent(peerNodeUid)}/rotate-token`,{method:'POST'}),
  deactivateSyncPeer: (peerNodeUid:string) => request<{ok:boolean}>(`/api/sync/peers/${encodeURIComponent(peerNodeUid)}`,{method:'DELETE'}),
  syncInbox: () => request<SyncInboxEvent[]>('/api/sync/inbox?limit=100'),
  backups: () => request<BackupsSnapshot>('/api/backups'),
  createBackup: (passphrase:string) => request<{filename:string;size_bytes:number;sha256:string;modified_at:string}>('/api/backups',{method:'POST',body:JSON.stringify({passphrase})}),
  verifyBackup: (filename:string,passphrase:string) => request<BackupVerifyResult>(`/api/backups/${encodeURIComponent(filename)}/verify`,{method:'POST',body:JSON.stringify({passphrase})}),
  downloadBackup: (filename:string) => download(`/api/backups/${encodeURIComponent(filename)}/download`),
};
