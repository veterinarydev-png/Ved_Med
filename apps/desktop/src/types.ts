export type BackupEntry = { filename:string; size_bytes:number; modified_at:string };
export type BackupsSnapshot = { configured:boolean; backup_supported?:boolean; storage_backend?:'local'|'supabase'|'s3'|'disabled'; destination:string|null; directory_available:boolean; directory_writable:boolean; items:BackupEntry[] };
export type SyncInboxStatus = 'received'|'applied'|'conflict'|'rejected';
export type SyncPeer = { peer_node_uid:string; display_name:string; allow_push:boolean; allow_pull:boolean; is_active:boolean; created_at:string; last_seen_at:string|null; remote_base_url:string|null; connection_configured:boolean; transport_enabled:boolean; transport_failure_count:number; transport_last_attempt_at:string|null; transport_last_success_at:string|null; transport_last_error:string|null };
export type SyncPeersSnapshot = { node_uid:string; peers:SyncPeer[] };
export type SyncInboxEvent = { source_node_uid:string; source_event_id:number|null; event_uid:string; entity_type:string; sync_uid:string; status:SyncInboxStatus; received_at:string; error:string|null };
export type SyncStatusSnapshot = { node_uid:string; node_name:string; created_at:string; peer_count:number; active_peer_count:number; outbox_pending:number; outbox_published:number; inbox_counts:Record<SyncInboxStatus,number>; open_conflicts:number; latest_outbox_at:string|null; latest_peer_seen_at:string|null; transport_enabled_peer_count:number; transport_mode:'staging_only'|'active' };
export type SyncPeerCreateResult = { peer_node_uid:string; display_name:string; token:string; token_display:'shown_once' };

export type BackupRestorePreflight = { ready:boolean; status:string; database_engine:string; database_check:string; storage_file_count:number; storage_size_bytes:number };
export type BackupVerifyResult = { valid:boolean; created_at:string; file_count:number; database_engine:string; size_bytes:number; sha256:string; restore_preflight?:BackupRestorePreflight };

export type User = {
  id: number;
  username: string;
  full_name: string;
  is_admin: boolean;
  is_primary_admin: boolean;
  must_change_password: boolean;
  is_active: boolean;
  photo_available?: boolean;
};

export type Owner = {
  id: number;
  owner_code: string;
  full_name: string;
  phone: string;
  email?: string | null;
  address?: string | null;
  notes?: string | null;
  archived: boolean;
  created_at: string;
};

export type Pet = {
  id: number;
  pet_code: string;
  owner_id: number;
  name: string;
  species: string;
  breed?: string | null;
  sex?: string | null;
  date_of_birth?: string | null;
  color?: string | null;
  distinguishing_marks?: string | null;
  microchip_id?: string | null;
  reproductive_status?: string | null;
  medical_history?: Record<string, unknown>;
};

export type Visit = {
  id: number;
  visit_code: string;
  pet_id: number;
  visited_at: string;
  chief_complaint: string;
  history?: string | null;
  assessment?: string | null;
  plan?: string | null;
};

export type Invoice = {
  id: number;
  invoice_code: string;
  owner_id: number;
  owner_name: string;
  pet_name: string;
  visit_code: string;
  subtotal: string;
  discount: string;
  total: string;
  currency: 'EGP';
  paid: string;
  outstanding: string;
  status: string;
  created_at: string;
};

export type CashbookEntry = {
  id: number;
  entry_code: string;
  direction: 'income' | 'expense';
  source_type: 'payment' | 'refund' | 'expense' | 'opening_balance' | 'supplier_credit_settlement';
  source_id: number;
  category: string;
  description: string;
  amount: string;
  currency: 'EGP';
  method: 'cash' | 'card' | 'bank_transfer' | 'wallet';
  reference?: string | null;
  occurred_at: string;
  created_by_name?: string | null;
};

export type CashbookSnapshot = {
  currency: 'EGP';
  summary: {
    opening_balance: string;
    total_income: string;
    total_expenses: string;
    net_movement: string;
    cash_balance: string;
    entries_count: number;
    opening_balance_set: boolean;
  };
  method_totals: Array<{method:string;income:string;expenses:string;net:string}>;
  entries: CashbookEntry[];
};

export type InventoryItem = {
  id:number; sku:string; name:string; category:'medication'|'vaccine'|'consumable'|'equipment';
  active_ingredient?:string|null; dosage_form?:string|null; stock_unit:string;
  reorder_level:string; default_sale_price?:string|null; is_active:boolean;
  on_hand:string; available_quantity:string; expired_quantity:string; unverified_quantity:string; low_stock:boolean;
};

export type InventoryUnitConversion = {
  id:number; inventory_item_id:number; unit_label:string; base_units_per_package:string;
  version:number; is_active:boolean; created_at?:string;
};

export type InventoryBatch = {
  id:number; item_id:number; sku:string; item_name:string; category:string; stock_unit:string; expiry_missing:boolean;
  receipt_id:number; receipt_code:string; supplier:string; batch_number:string;
  receipt_unit_label:string; receipt_quantity:string; base_units_per_receipt_unit:string;
  expiry_date?:string|null; received_quantity:string; remaining_quantity:string;
  unit_cost?:string; received_at:string; expired:boolean;
};

export type InventoryReceipt = {
  id:number; receipt_code:string; supplier:string; reference?:string|null;
  status:'unpaid'|'paid'; total_cost?:string; payment_method?:string|null;
  received_at:string; paid_at?:string|null; created_by_name?:string|null;
};

export type SupplierReturnDocument = {
  id:number; return_code:string; supplier:string; credit_note_number?:string|null;
  reason:string; total_credit?:string; settled_amount?:string; outstanding_credit?:string;
  status:'issued'|'partially_settled'|'settled'; created_at:string; created_by_name?:string|null;
};

export type SupplierCreditSettlement = {
  id:number; amount:string; method:'cash'|'card'|'bank_transfer'|'wallet';
  reference?:string|null; received_at:string; created_by_name?:string|null;
};

export type StockMovement = {
  id:number; movement_code:string; item_id:number; item_name:string; sku:string;
  batch_id:number; batch_number:string; source_type:'receipt'|'prescription'|'vaccination'|'adjustment';
  source_id:number; direction:'in'|'out'; quantity:string; unit_cost?:string;
  reason:string; occurred_at:string; created_by_name:string;
};

export type ExpenseCreate = {
  category: string;
  description: string;
  amount: string;
  method: string;
  reference?: string;
  vendor?: string;
  notes?: string;
};

export type StaffUser = User;


export type MedicalVital = {
  id: number; weight_kg?: number | null; temperature_c?: number | null;
  heart_rate_bpm?: number | null; respiratory_rate_min?: number | null;
  mucous_membranes?: string | null; crt_seconds?: number | null;
  hydration?: string | null; body_condition_score?: number | null;
  pain_score?: number | null; notes?: string | null;
};
export type MedicalDiagnosis = {id:number; name:string; status:string; notes?:string|null};
export type MedicalPrescription = {id:number; medication_name:string; active_ingredient?:string|null; dose:string; route:string; frequency:string; duration:string; instructions?:string|null};
export type MedicalDiagnosticTest = {id:number; test_name:string; specimen?:string|null; result?:string|null; reference_range?:string|null; status:string; performed_at?:string|null; notes?:string|null};
export type MedicalProcedure = {id:number; procedure_name:string; performed_at?:string|null; surgeon?:string|null; anesthesia?:string|null; findings?:string|null; complications?:string|null; notes?:string|null};
export type AnesthesiaObservation = {
  id:number; recorded_at:string; heart_rate_bpm?:number|null; respiratory_rate_min?:number|null;
  spo2_percent?:number|null; etco2_mmhg?:number|null; bp_systolic_mmhg?:number|null;
  bp_diastolic_mmhg?:number|null; bp_mean_mmhg?:number|null; temperature_c?:number|null;
  anesthetic_depth?:string|null; notes?:string|null;
};
export type AnesthesiaRecord = {
  id:number; visit_id:number; procedure_id?:number|null; asa_status?:string|null; fasted_hours?:number|null;
  preanesthetic_assessment?:string|null; premedication?:string|null; induction_agent?:string|null;
  induction_dose?:string|number|null; induction_dose_unit?:string|null; induction_route?:string|null;
  maintenance_agent?:string|null; maintenance_mode?:string|null; oxygen_flow_l_min?:number|null;
  airway_device?:string|null; airway_size?:string|null; analgesia?:string|null; fluid_therapy?:string|null;
  complications?:string|null; recovery_status?:string|null; recovery_notes?:string|null; anesthetist?:string|null;
  notes?:string|null; observations:AnesthesiaObservation[];
};
export type MedicalReportVisit = Visit & {
  subjective?: string | null; objective?: string | null;
  vitals?: MedicalVital[]; diagnoses?: MedicalDiagnosis[];
  prescriptions?: MedicalPrescription[]; diagnostic_tests?: MedicalDiagnosticTest[];
  procedures?: MedicalProcedure[]; anesthesia_records?:Array<{record:AnesthesiaRecord;observations:AnesthesiaObservation[]}>;
};
export type MedicalVaccination = {
  id:number; vaccine_name:string; manufacturer?:string|null; indication?:string|null;
  administered_at:string; dose_value?:string|number|null; dose_unit?:string|null;
  volume_ml?:string|number|null; concentration?:string|null; route?:string|null;
  injection_site?:string|null; lot_number?:string|null; batch_expiry?:string|null;
  booster_at?:string|null; administered_by?:string|null; notes?:string|null;
};
export type MedicalHospitalization = {
  id:number; admitted_at:string; discharged_at?:string|null; reason:string;
  ward_or_cage?:string|null; status:string; care_notes?:string|null; discharge_notes?:string|null;
};
export type MedicalFollowUp = {id:number; due_at:string; description:string; status:string; visit_id?:number|null};
export type MedicalAttachment = {id:number; visit_id?:number|null; original_name:string; content_type:string; size_bytes:number; sha256:string; uploaded_at:string};
export type PetMedicalReport = {
  pet: Pet; owner?: Owner | null; medical_history?: Record<string, unknown>;
  visits?: MedicalReportVisit[]; vaccinations?: MedicalVaccination[];
  hospitalizations?: MedicalHospitalization[]; followups?: MedicalFollowUp[];
  attachments?: MedicalAttachment[];
};


export type InvoiceDetail = Invoice & {
  clinic_name: string; clinic_phone: string; clinic_email?: string | null;
  clinic_address?: string | null; clinic_license_number?: string | null;
  owner_phone: string; pet_id: number; pet_species: string; visit_id: number;
  items: Array<{
    id:number;description:string;quantity:string;unit_price:string;line_total:string;
    inventory_item_id?:number|null;inventory_sku?:string|null;inventory_name?:string|null;
    inventory_unit_label?:string|null;base_units_per_sale_unit?:string|null;
    stock_allocations?:Array<{movement_id:number;batch_id:number;batch_number:string;quantity:string;returned_quantity:string;returnable_quantity:string;movement_code:string}>;
  }>;
  payments: Array<{id:number;amount:string;method:string;reference?:string|null;kind:'payment'|'refund';paid_at:string;created_by:number}>;
};


export type ClinicProfile = {
  name: string; phone: string; email?: string | null; address?: string | null;
  license_number?: string | null; currency: 'EGP'; currency_locked: boolean; local_first: boolean;
};


export type PatientTimelineItem = {
  type: 'visit' | 'vaccination' | 'followup';
  at: string;
  id: number;
  title: string;
  code?: string;
  status?: string;
};
