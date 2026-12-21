import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { api, clearToken, getToken, setToken, SESSION_EXPIRED_EVENT } from './api';
import type { ClinicProfile, MedicalAttachment, Owner, Pet, User, Visit, PetMedicalReport } from './types';
import UsersPage from './UsersPage';
import FinancePage from './FinancePage';
import InventoryPage from './InventoryPage';
import BackupPage from './BackupPage';
import ClinicalEntryPanel from './ClinicalEntryPanel';
import ClinicalRecordsPanel from './ClinicalRecordsPanel';
import ClinicSettingsPage from './ClinicSettingsPage';
import PatientTimeline from './PatientTimeline';

type Section = 'overview' | 'owners' | 'cases' | 'audit' | 'users' | 'finance' | 'inventory' | 'backups' | 'settings';

function ErrorNotice({ children }: {children: ReactNode}) {
  return <div className="notice error" role="alert">{children}</div>;
}

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [clinicProfile, setClinicProfile] = useState<ClinicProfile>({name:'Vet med Veterinary Clinic',phone:'',email:null,address:null,license_number:null,currency:'EGP',currency_locked:false,local_first:true});
  const [permissions, setPermissions] = useState<string[]>([]);
  const [section, setSection] = useState<Section>('overview');
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [permissionsReady, setPermissionsReady] = useState(false);
  const [serverOnline, setServerOnline] = useState(false);
  const [error, setError] = useState('');
  const [owners, setOwners] = useState<Owner[]>([]);
  const [ownersLoading, setOwnersLoading] = useState(false);
  const [timelineRefresh, setTimelineRefresh] = useState(0);
  const [query, setQuery] = useState('');
  const [selectedOwner, setSelectedOwner] = useState<Owner | null>(null);
  const [selectedPet, setSelectedPet] = useState<Pet | null>(null);
  const [ownerPets, setOwnerPets] = useState<Pet[]>([]);
  const [visits, setVisits] = useState<Visit[]>([]);
  const [medicalReport, setMedicalReport] = useState<PetMedicalReport | null>(null);
  const [attachmentPreview, setAttachmentPreview] = useState<{url:string;name:string;contentType:string}|null>(null);
  const [attachmentPreviewLoading, setAttachmentPreviewLoading] = useState<number|null>(null);
  const attachmentPreviewRequestId = useRef(0);
  const attachmentPreviewContext = useRef<{petId:number|null;userId:number|null}>({
    petId:selectedPet?.id ?? null,
    userId:user?.id ?? null,
  });
  attachmentPreviewContext.current = {petId:selectedPet?.id ?? null,userId:user?.id ?? null};
  const [reportLoading, setReportLoading] = useState(false);
  const [auditRows, setAuditRows] = useState<Array<Record<string, unknown>>>([]);
  const [auditLoaded, setAuditLoaded] = useState(false);
  const [auditLiveConnected, setAuditLiveConnected] = useState(false);
  const auditLastId = useRef(0);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditVerification, setAuditVerification] = useState<{valid:boolean;first_invalid_event_id:number|null}|null>(null);
  const auditRequestId = useRef(0);
  const accountGeneration = useRef(0);
  const currentUserId = useRef<number | null>(null);
  const clinicalRequestId = useRef(0);
  const [showOwnerForm, setShowOwnerForm] = useState(false);
  const [showOwnerEdit, setShowOwnerEdit] = useState(false);
  const [showPetForm, setShowPetForm] = useState(false);
  const [showPetEdit, setShowPetEdit] = useState(false);
  const [showVisitForm, setShowVisitForm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [showBootstrap, setShowBootstrap] = useState(false);
  const [showPasswordChange, setShowPasswordChange] = useState(false);
  const [ownerPhotoUrl, setOwnerPhotoUrl] = useState<string | null>(null);
  const [ownerPhotoRefresh, setOwnerPhotoRefresh] = useState(0);
  const [petPhotoRefresh, setPetPhotoRefresh] = useState(0);
  const [selectedPetPhotoAvailable, setSelectedPetPhotoAvailable] = useState(false);

  function setActiveUser(nextUser: User | null) {
    accountGeneration.current += 1;
    currentUserId.current = nextUser?.id ?? null;
    auditRequestId.current += 1;
    clinicalRequestId.current += 1;
    setUser(nextUser);
    setPermissions([]);
    setPermissionsReady(false);
    setOwners([]);
    setOwnerPets([]);
    setVisits([]);
    setMedicalReport(null);
    setSelectedOwner(null);
    setSelectedPet(null);
    setOwnerPhotoUrl(null);
    setSelectedPetPhotoAvailable(false);
    setAuditRows([]);
    setAuditLoaded(false);
    setAuditLiveConnected(false);
    setAuditVerification(null);
    setAttachmentPreview(null);
    setAttachmentPreviewLoading(null);
    auditLastId.current = 0;
  }

  const canViewAudit = !!user && !user.must_change_password && permissionsReady &&
    (user.is_admin || permissions.includes('audit.view'));

  useEffect(() => {
    const handleSessionExpired = () => {
      setActiveUser(null);
      setSection('overview');
      setMobileNavOpen(false);
      setShowOwnerForm(false);
      setShowOwnerEdit(false);
      setShowPetForm(false);
      setShowPetEdit(false);
      setShowVisitForm(false);
      setShowBootstrap(false);
      setShowPasswordChange(false);
      setBusy(false);
      setError('انتهت صلاحية الجلسة أو تم إلغاؤها. سجّل الدخول مرة أخرى.');
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
  }, []);

  useEffect(() => { api.publicClinic().then(value => setClinicProfile(current => ({...current, ...value}))).catch(() => undefined); }, []);
  useEffect(() => { if (!user) return; api.clinic().then(setClinicProfile).catch(() => undefined); }, [user?.id]);

  useEffect(() => {
    attachmentPreviewRequestId.current += 1;
    setAttachmentPreview(null);
    setAttachmentPreviewLoading(null);
  }, [selectedPet?.id, user?.id]);

  useEffect(() => {
    const url = attachmentPreview?.url;
    if (!url) return;
    return () => URL.revokeObjectURL(url);
  }, [attachmentPreview?.url]);

  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    setOwnerPhotoUrl(null);
    if (!selectedOwner) return () => { cancelled = true; };
    api.ownerPhoto(selectedOwner.id).then(blob => {
      objectUrl = URL.createObjectURL(blob);
      if (cancelled) URL.revokeObjectURL(objectUrl);
      else setOwnerPhotoUrl(objectUrl);
    }).catch(() => { if (!cancelled) setOwnerPhotoUrl(null); });
    return () => { cancelled = true; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [selectedOwner?.id, ownerPhotoRefresh]);

  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    setSelectedPetPhotoAvailable(false);
    if (!selectedPet) return () => { cancelled = true; };
    api.petPhoto(selectedPet.id).then(blob => {
      objectUrl = URL.createObjectURL(blob);
      if (cancelled) URL.revokeObjectURL(objectUrl);
      else setSelectedPetPhotoAvailable(true);
    }).catch(() => { if (!cancelled) setSelectedPetPhotoAvailable(false); });
    return () => { cancelled = true; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [selectedPet?.id, petPhotoRefresh]);

  useEffect(() => {
    if (!getToken()) { setLoading(false); return; }
    api.me().then(setActiveUser).catch(() => { clearToken(); setActiveUser(null); }).finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    let active = true;
    if (!user) {
      setPermissions([]);
      setPermissionsReady(false);
      return () => { active = false; };
    }
    if (user.must_change_password) {
      setPermissions([]);
      setPermissionsReady(false);
      return () => { active = false; };
    }
    if (user.is_admin) {
      setPermissions([]);
      setPermissionsReady(true);
      return () => { active = false; };
    }
    setPermissionsReady(false);
    api.myPermissions()
      .then(result => { if (active) setPermissions(result.permissions); })
      .catch((e: Error) => { if (active) { setPermissions([]); setError(e.message); } })
      .finally(() => { if (active) setPermissionsReady(true); });
    return () => { active = false; };
  }, [user]);

  useEffect(() => {
    if (!user) { setServerOnline(false); return; }
    let active = true;
    const check = () => api.health()
      .then(() => { if (active) setServerOnline(true); })
      .catch(() => { if (active) setServerOnline(false); });
    void check();
    const timer = window.setInterval(() => { void check(); }, 15000);
    return () => { active = false; window.clearInterval(timer); };
  }, [user]);

  useEffect(() => {
    if (!user || !permissionsReady) return;
    let active = true;
    const canViewOwners = user.is_admin || permissions.includes('owners.view');
    if (section === 'owners' || section === 'cases' || section === 'overview') {
      if (canViewOwners) {
        setOwnersLoading(true);
        api.owners(query).then(result => { if (active) setOwners(result); })
          .catch((e: Error) => { if (active) setError(e.message); })
          .finally(() => { if (active) setOwnersLoading(false); });
      }
      else if (active) setOwners([]);
    }
    return () => { active = false; };
  }, [user, section, query, permissions, permissionsReady]);

  useEffect(() => {
    if (section === 'audit' && canViewAudit) void loadAudit();
  }, [user, section, canViewAudit]);

  useEffect(() => {
    const token = getToken();
    if (!token || !canViewAudit || !user?.is_admin || section !== 'audit' || !auditLoaded) {
      setAuditLiveConnected(false);
      return;
    }
    const controller = new AbortController();
    let active = true;
    let retryTimer: number | undefined;
    const isCurrent = () => active && getToken() === token;

    const connect = async () => {
      if (!isCurrent()) return;
      try {
        await api.watchAudit(
          auditLastId.current,
          row => {
            if (!isCurrent()) return;
            const id = Number(row.id) || 0;
            if (id <= auditLastId.current) return;
            auditLastId.current = id;
            setAuditRows(current => {
              const byId = new Map<string, Record<string, unknown>>();
              for (const item of [...current, row]) byId.set(String(item.id), item);
              return [...byId.values()]
                .sort((a, b) => (Number(b.id) || 0) - (Number(a.id) || 0))
                .slice(0, 200);
            });
          },
          controller.signal,
          () => { if (isCurrent()) setAuditLiveConnected(true); },
        );
      } catch {
        if (isCurrent() && !controller.signal.aborted) setAuditLiveConnected(false);
      }
      if (isCurrent()) {
        retryTimer = window.setTimeout(() => { void connect(); }, 1500);
      }
    };

    void connect();
    return () => {
      active = false;
      controller.abort();
      setAuditLiveConnected(false);
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
    };
  }, [user?.id, user?.is_admin, section, auditLoaded, canViewAudit]);

  const stats = useMemo(() => ({ owners: owners.length }), [owners]);
  const can = (key: string) => !!user?.is_admin || permissions.includes(key);

  function navigate(target: Section) { setSection(target); setMobileNavOpen(false); }

  async function loadAudit() {
    const token = getToken();
    if (!canViewAudit || !token) return;
    const requestId = ++auditRequestId.current;
    const generation = accountGeneration.current;
    const userId = currentUserId.current;
    setAuditLoading(true); setAuditLoaded(false); setError(''); setAuditVerification(null);
    setAuditRows([]);
    try {
      const rows = await api.audit();
      if (requestId !== auditRequestId.current || getToken() !== token ||
          generation !== accountGeneration.current || userId !== currentUserId.current) return;
      auditLastId.current = Math.max(0, ...rows.map(row => Number(row.id) || 0));
      setAuditRows(rows);
      setAuditLoaded(true);
    }
    catch (e) {
      if (requestId === auditRequestId.current && getToken() === token &&
          generation === accountGeneration.current && userId === currentUserId.current) {
        setError((e as Error).message);
      }
    }
    finally {
      if (requestId === auditRequestId.current && generation === accountGeneration.current && userId === currentUserId.current) {
        setAuditLoading(false);
      }
    }
  }

  async function verifyAudit() {
    const token = getToken();
    if (!canViewAudit || !token) return;
    const requestId = ++auditRequestId.current;
    const generation = accountGeneration.current;
    const userId = currentUserId.current;
    setAuditLoading(true); setError('');
    try {
      const result = await api.verifyAudit();
      if (requestId === auditRequestId.current && getToken() === token &&
          generation === accountGeneration.current && userId === currentUserId.current) {
        setAuditVerification(result);
      }
    } catch (e) {
      if (requestId === auditRequestId.current && getToken() === token &&
          generation === accountGeneration.current && userId === currentUserId.current) setError((e as Error).message);
    } finally {
      if (requestId === auditRequestId.current && generation === accountGeneration.current && userId === currentUserId.current) {
        setAuditLoading(false);
      }
    }
  }

  async function submitBootstrap(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(''); setBusy(true);
    const data = new FormData(event.currentTarget);
    const username = String(data.get('username'));
    const password = String(data.get('password'));
    try {
      await api.bootstrap({ token: String(data.get('token')), username, full_name: String(data.get('full_name')), password });
      const result = await api.login(username, password);
      setToken(result.access_token); setActiveUser(result.user); setShowBootstrap(false);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function submitLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(''); setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      const result = await api.login(String(data.get('username')), String(data.get('password')));
      setToken(result.access_token); setActiveUser(result.user);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function submitPasswordChange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(''); setBusy(true);
    const data = new FormData(event.currentTarget);
    const newPassword = String(data.get('new_password'));
    if (newPassword !== String(data.get('confirm_password'))) {
      setError('كلمتا المرور الجديدتان غير متطابقتين.');
      setBusy(false);
      return;
    }
    const generation = accountGeneration.current;
    const userId = currentUserId.current;
    try {
      const updated = await api.changePassword({
        current_password: String(data.get('current_password')),
        new_password: newPassword,
      });
      if (generation !== accountGeneration.current || userId !== currentUserId.current) return;
      setUser(updated);
      setShowPasswordChange(false);
      setError('');
    } catch (e) {
      if (generation === accountGeneration.current && userId === currentUserId.current) setError((e as Error).message);
    } finally {
      if (generation === accountGeneration.current && userId === currentUserId.current) setBusy(false);
    }
  }

  async function refreshOwners() {
    setOwnersLoading(true); setError('');
    try { setOwners(await api.owners(query)); }
    catch (e) { setError((e as Error).message); }
    finally { setOwnersLoading(false); }
  }

  async function openOwner(owner: Owner) {
    const generation = accountGeneration.current;
    const userId = currentUserId.current;
    const requestId = ++clinicalRequestId.current;
    setError(''); setSelectedOwner(owner); setSelectedPet(null); setVisits([]); setMedicalReport(null); setOwnerPets([]);
    try {
      const result = await api.owner(owner.id);
      if (generation !== accountGeneration.current || userId !== currentUserId.current || requestId !== clinicalRequestId.current) return;
      setOwnerPets(result.pets || []);
      navigate('cases');
    } catch (e) {
      if (generation === accountGeneration.current && userId === currentUserId.current && requestId === clinicalRequestId.current) setError((e as Error).message);
    }
  }

  async function openPet(pet: Pet) {
    const generation = accountGeneration.current;
    const userId = currentUserId.current;
    const requestId = ++clinicalRequestId.current;
    setError(''); setSelectedPet(pet); setMedicalReport(null); setVisits([]); setReportLoading(true);
    try {
      if (user?.is_admin || permissions.includes('reports.view')) {
        const report = await api.petMedicalReport(pet.id);
        if (generation !== accountGeneration.current || userId !== currentUserId.current || requestId !== clinicalRequestId.current) return;
        setMedicalReport(report);
        setVisits(report.visits || []);
      } else {
        const records = await api.visits(pet.id);
        if (generation !== accountGeneration.current || userId !== currentUserId.current || requestId !== clinicalRequestId.current) return;
        setVisits(records);
      }
    } catch (e) {
      if (generation === accountGeneration.current && userId === currentUserId.current && requestId === clinicalRequestId.current) setError((e as Error).message);
    } finally {
      if (generation === accountGeneration.current && userId === currentUserId.current && requestId === clinicalRequestId.current) setReportLoading(false);
    }
  }

  async function uploadOwnerPhoto(file: File) {
    if (!selectedOwner) return;
    setBusy(true); setError('');
    try { await api.uploadOwnerPhoto(selectedOwner.id, file); setOwnerPhotoRefresh(v => v + 1); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function uploadPetPhoto(file: File) {
    if (!selectedPet) return;
    setBusy(true); setError('');
    try { await api.uploadPetPhoto(selectedPet.id, file); setPetPhotoRefresh(v => v + 1); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function deleteOwnerPhoto() {
    if (!selectedOwner || !window.confirm('حذف صورة المالك؟')) return;
    setBusy(true); setError('');
    try { await api.deleteOwnerPhoto(selectedOwner.id); setOwnerPhotoRefresh(v => v + 1); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function deletePetPhoto() {
    if (!selectedPet || !window.confirm('حذف صورة الحيوان؟')) return;
    setBusy(true); setError('');
    try { await api.deletePetPhoto(selectedPet.id); setPetPhotoRefresh(v => v + 1); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addOwner(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    const data = new FormData(event.currentTarget);
    try {
      const owner = await api.createOwner({ full_name: String(data.get('full_name')), phone: String(data.get('phone')), email: String(data.get('email') || ''), address: String(data.get('address') || '') });
      setShowOwnerForm(false); await refreshOwners(); await openOwner(owner);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addPet(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!selectedOwner) return; setBusy(true); setError('');
    const data = new FormData(event.currentTarget);
    try {
      const createdPet = await api.createPet(selectedOwner.id, {
        name: String(data.get('name')).trim(), species: String(data.get('species')).trim(),
        breed: String(data.get('breed') || '').trim() || undefined,
        sex: String(data.get('sex') || '') || undefined,
        date_of_birth: String(data.get('date_of_birth') || '') || undefined,
        color: String(data.get('color') || '').trim() || undefined,
        distinguishing_marks: String(data.get('distinguishing_marks') || '').trim() || undefined,
        microchip_id: String(data.get('microchip_id') || '').trim() || undefined,
        reproductive_status: String(data.get('reproductive_status') || '').trim() || undefined,
      });
      const result = await api.owner(selectedOwner.id);
      setOwnerPets(result.pets);
      setShowPetForm(false);
      await openPet(createdPet);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function editOwner(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!selectedOwner) return; setBusy(true); setError('');
    const data = new FormData(event.currentTarget);
    try {
      await api.updateOwner(selectedOwner.id, {
        full_name: String(data.get('full_name')).trim(), phone: String(data.get('phone')).trim(),
        email: String(data.get('email') || '').trim() || undefined,
        address: String(data.get('address') || '').trim() || undefined,
        notes: String(data.get('notes') || '').trim() || undefined,
      });
      const result = await api.owner(selectedOwner.id);
      setSelectedOwner(result.owner); setOwnerPets(result.pets);
      await refreshOwners(); setShowOwnerEdit(false);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function editPet(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!selectedPet || !selectedOwner) return; setBusy(true); setError('');
    const data = new FormData(event.currentTarget);
    try {
      await api.updatePet(selectedPet.id, {
        name: String(data.get('name')).trim(), species: String(data.get('species')).trim(),
        breed: String(data.get('breed') || '').trim() || undefined,
        sex: String(data.get('sex') || '') || undefined,
        date_of_birth: String(data.get('date_of_birth') || '') || undefined,
        color: String(data.get('color') || '').trim() || undefined,
        distinguishing_marks: String(data.get('distinguishing_marks') || '').trim() || undefined,
        microchip_id: String(data.get('microchip_id') || '').trim() || undefined,
        reproductive_status: String(data.get('reproductive_status') || '').trim() || undefined,
      });
      const [petResult, ownerResult] = await Promise.all([api.pet(selectedPet.id), api.owner(selectedOwner.id)]);
      setSelectedPet(petResult.pet); setSelectedOwner(ownerResult.owner); setOwnerPets(ownerResult.pets);
      setShowPetEdit(false);
      if (user?.is_admin || permissions.includes('reports.view')) {
        const report = await api.petMedicalReport(selectedPet.id); setMedicalReport(report); setVisits(report.visits || []);
      }
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function archiveCurrentOwner() {
    if (!selectedOwner || !window.confirm(`سيتم أرشفة المالك ${selectedOwner.full_name} وجميع حيواناته. لن تُحذف السجلات الطبية نهائيًا. هل تريد المتابعة؟`)) return;
    setBusy(true); setError('');
    try {
      await api.archiveOwner(selectedOwner.id);
      setSelectedOwner(null); setSelectedPet(null); setOwnerPets([]); setMedicalReport(null);
      await refreshOwners(); navigate('owners');
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function archiveCurrentPet() {
    if (!selectedPet || !selectedOwner || !window.confirm(`أرشفة ملف ${selectedPet.name}؟ ستظل بياناته محفوظة ولا يظهر ضمن الملفات النشطة.`)) return;
    setBusy(true); setError('');
    try {
      await api.archivePet(selectedPet.id);
      const result = await api.owner(selectedOwner.id);
      setOwnerPets(result.pets); setSelectedPet(null); setMedicalReport(null); setVisits([]);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function dischargeHospitalization(id:number) {
    const enteredNotes = window.prompt('ملاحظات الخروج (اختياري):');
    if (enteredNotes === null) return;
    const discharge_notes = enteredNotes;
    setBusy(true); setError('');
    try {
      await api.dischargeHospitalization(id, discharge_notes);
      if (selectedPet && (user?.is_admin || permissions.includes('reports.view'))) {
        const report = await api.petMedicalReport(selectedPet.id); setMedicalReport(report); setVisits(report.visits || []);
      }
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function previewMedicalAttachment(attachment:MedicalAttachment) {
    const type = attachment.content_type.toLowerCase().split(';')[0].trim();
    const previewableImage = ['image/jpeg','image/png','image/webp','image/gif'].includes(type);
    if (!previewableImage && type !== 'application/pdf') return;

    const petId = selectedPet?.id ?? null;
    const userId = user?.id ?? null;
    if (petId === null || userId === null) return;
    const requestId = ++attachmentPreviewRequestId.current;
    const isCurrentRequest = () =>
      attachmentPreviewRequestId.current === requestId &&
      attachmentPreviewContext.current.petId === petId &&
      attachmentPreviewContext.current.userId === userId;

    setAttachmentPreviewLoading(attachment.id);
    setError('');
    try {
      const blob = await api.downloadAttachment(attachment.id);
      // A user may switch patients or accounts while the protected download is in flight.
      // Never display a previous patient's attachment in the newly selected record.
      if (!isCurrentRequest()) return;
      const previewBlob = blob.type ? blob : new Blob([blob], {type});
      const url = URL.createObjectURL(previewBlob);
      setAttachmentPreview({url,name:attachment.original_name,contentType:type});
    } catch (e) {
      if (isCurrentRequest()) setError((e as Error).message);
    } finally {
      if (isCurrentRequest()) setAttachmentPreviewLoading(null);
    }
  }

  async function downloadMedicalAttachment(id:number, fileName:string) {
    const context = attachmentPreviewContext.current;
    const generation = accountGeneration.current;
    const isCurrentRequest = () =>
      generation === accountGeneration.current &&
      context.petId !== null &&
      attachmentPreviewContext.current.petId === context.petId &&
      attachmentPreviewContext.current.userId === context.userId;
    if (!isCurrentRequest()) return;
    setError('');
    try {
      const blob = await api.downloadAttachment(id);
      // Do not release a protected patient's file into a different account or case.
      if (!isCurrentRequest()) return;
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a'); anchor.href = url; anchor.download = fileName;
      document.body.appendChild(anchor); anchor.click(); anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1500);
    } catch (e) { if (isCurrentRequest()) setError((e as Error).message); }
  }

  async function deleteMedicalAttachment(id:number) {
    if (!selectedPet || !window.confirm('حذف هذا المرفق من الملف الطبي؟ سيتم تسجيل العملية في سجل التدقيق.')) return;
    const petId = selectedPet.id;
    const userId = currentUserId.current;
    const generation = accountGeneration.current;
    const isCurrentRequest = () =>
      generation === accountGeneration.current &&
      userId !== null &&
      currentUserId.current === userId &&
      attachmentPreviewContext.current.petId === petId &&
      attachmentPreviewContext.current.userId === userId;
    setBusy(true); setError('');
    try {
      await api.deleteAttachment(id);
      if (!isCurrentRequest()) return;
      const report = await api.petMedicalReport(petId);
      if (!isCurrentRequest()) return;
      setMedicalReport(report); setVisits(report.visits || []);
    } catch (e) { if (isCurrentRequest()) setError((e as Error).message); }
    finally { if (isCurrentRequest()) setBusy(false); }
  }

  async function addVisit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!selectedPet) return; setBusy(true); setError('');
    const data = new FormData(event.currentTarget);
    try {
      await api.createVisit(selectedPet.id, {
        chief_complaint: String(data.get('chief_complaint')).trim(),
        history: String(data.get('history') || '').trim() || undefined,
        subjective: String(data.get('subjective') || '').trim() || undefined,
        objective: String(data.get('objective') || '').trim() || undefined,
        assessment: String(data.get('assessment') || '').trim() || undefined,
        plan: String(data.get('plan') || '').trim() || undefined,
      });
      if (user?.is_admin || permissions.includes('reports.view')) { const report = await api.petMedicalReport(selectedPet.id); setMedicalReport(report); setVisits(report.visits || []); } else { setVisits(await api.visits(selectedPet.id)); } setShowVisitForm(false); setTimelineRefresh(v => v + 1);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  function logout() {
    // Revoke with the current token, then invalidate the local session immediately.
    if (getToken()) void api.logout().catch(() => undefined);
    clearToken();
    setActiveUser(null);
    setShowPasswordChange(false);
    setBusy(false);
    setError('');
  }

  if (loading) return <div className="loading-screen">جاري تحميل Vet med…</div>;
  if (user?.must_change_password || showPasswordChange) return <main className="login-screen"><section className="login-card">
    <div className="brand-mark">VM</div><p className="eyebrow">ACCOUNT SECURITY</p>
    <h1>تغيير كلمة المرور</h1>
    <p className="muted">{user?.must_change_password ? 'هذه كلمة مرور مؤقتة. يجب تعيين كلمة مرور جديدة قبل استخدام النظام.' : 'أدخل كلمة مرورك الحالية ثم اختر كلمة مرور جديدة لا تقل عن 12 حرفًا.'}</p>
    {error && <ErrorNotice>{error}</ErrorNotice>}
    <form onSubmit={submitPasswordChange} className="form-stack">
      <label>كلمة المرور الحالية<input name="current_password" type="password" required autoComplete="current-password"/></label>
      <label>كلمة المرور الجديدة<input name="new_password" type="password" required minLength={12} autoComplete="new-password"/></label>
      <label>تأكيد كلمة المرور الجديدة<input name="confirm_password" type="password" required minLength={12} autoComplete="new-password"/></label>
      <button type="submit" className="primary full" disabled={busy}>{busy ? 'جارٍ الحفظ…' : 'حفظ كلمة المرور والمتابعة'}</button>
    </form>
    <button type="button" className="text-button" onClick={() => void logout()}>تسجيل الخروج</button>
  </section></main>;
  if (!user) return <main className="login-screen"><section className="login-card">
    <div className="brand-mark">VM</div><p className="eyebrow">VETERINARY PRACTICE MANAGEMENT</p>
    <h1>Vet med</h1><p className="muted">سجل طبي متكامل لإدارة العيادة البيطرية</p>
    {error && <ErrorNotice>{error}</ErrorNotice>}
    {!showBootstrap ? <form onSubmit={submitLogin} className="form-stack">
      <label>اسم المستخدم<input name="username" required autoComplete="username" placeholder="username" /></label>
      <label>كلمة المرور<input name="password" type="password" required autoComplete="current-password" placeholder="••••••••••••" /></label>
      <button type="submit" className="primary full" disabled={busy}>{busy ? 'جارٍ الدخول…' : 'تسجيل الدخول'}</button>
    </form> : <form onSubmit={submitBootstrap} className="form-stack">
      <label>رمز الإعداد الأولي<input name="token" required autoComplete="off"/></label>
      <label>الاسم الكامل<input name="full_name" required minLength={2}/></label>
      <label>اسم المدير<input name="username" required minLength={3}/></label>
      <label>كلمة مرور قوية<input name="password" type="password" required minLength={12}/></label>
      <button type="submit" className="primary full" disabled={busy}>{busy ? 'جارٍ الإنشاء…' : 'إنشاء المدير الأول'}</button>
    </form>}
    <button type="button" className="text-button bootstrap-toggle" onClick={() => {setShowBootstrap(v=>!v);setError('');}}>{showBootstrap ? 'العودة لتسجيل الدخول' : 'إعداد المدير لأول مرة'}</button>
    <small className="muted">الإعداد الأولي يتم من جهاز الخادم الرئيسي باستخدام الرمز الذي ظهر في نافذة PowerShell. لاستعراضه مرة أخرى، افتح PowerShell كمسؤول وشغّل: <code dir="ltr">C:\ProgramData\VetMed\scripts\show-bootstrap-token.ps1</code>.</small>
  </section></main>;

  return <div className="app-shell">
    <aside className={mobileNavOpen ? "sidebar mobile-open" : "sidebar"}>
      <div className="brand"><div className="brand-mark small">VM</div><div><strong>Vet med</strong><span>Clinic workspace</span></div></div>
      <div className="nav-label">مساحة العمل</div>
      <nav>
        <button type="button" className={section === 'overview' ? 'nav active' : 'nav'} onClick={() => navigate('overview')}><span>▦</span> نظرة عامة</button>
        {can('owners.view') && <button type="button" className={section === 'owners' ? 'nav active' : 'nav'} onClick={() => {navigate('owners'); setSelectedOwner(null); setSelectedPet(null);}}><span>♧</span> أصحاب الحيوانات</button>}
        {can('pets.view') && can('owners.view') && <button type="button" className={section === 'cases' ? 'nav active' : 'nav'} onClick={() => navigate('cases')}><span>▤</span> الملفات الطبية</button>}
        {canViewAudit && <button type="button" className={section === 'audit' ? 'nav active' : 'nav'} onClick={() => navigate('audit')}><span>◷</span> سجل التدقيق</button>}
        {can('users.view') && <button type="button" className={section === 'users' ? 'nav active' : 'nav'} onClick={() => navigate('users')}><span>♙</span> المستخدمون والصلاحيات</button>}
        {can('finance.view') && <button type="button" className={section === 'finance' ? 'nav active' : 'nav'} onClick={() => navigate('finance')}><span>💰</span> المالية</button>}
        {can('inventory.view') && <button type="button" className={section === 'inventory' ? 'nav active' : 'nav'} onClick={() => navigate('inventory')}><span>💊</span> المخزون والأدوية</button>}
        {can('backups.view') && <button type="button" className={section === 'backups' ? 'nav active' : 'nav'} onClick={() => navigate('backups')}><span>▣</span> النسخ الاحتياطي</button>}
        {can('clinic.manage') && <button type="button" className={section === 'settings' ? 'nav active' : 'nav'} onClick={() => navigate('settings')}><span>⚙</span> إعدادات العيادة</button>}
      </nav>
      <div className="sidebar-bottom"><div className="user-chip"><div className="avatar">{user.full_name.slice(0,1)}</div><div className="user-info"><b>{user.full_name}</b><span>{user.is_primary_admin ? 'المدير الرئيسي' : user.is_admin ? 'مدير النظام' : 'موظف'}</span></div></div><button type="button" className="logout" onClick={() => { setError(''); setShowPasswordChange(true); }}>تغيير كلمة المرور</button><button type="button" className="logout" onClick={logout}>تسجيل الخروج ↗</button></div>
    </aside>
    {mobileNavOpen && <button type="button" className="mobile-nav-backdrop" aria-label="إغلاق القائمة" onClick={() => setMobileNavOpen(false)} />}
    <main className="main-area">
      <header className="topbar"><button type="button" className="mobile-menu-toggle" aria-label={mobileNavOpen ? "إغلاق القائمة" : "فتح القائمة"} aria-expanded={mobileNavOpen} onClick={() => setMobileNavOpen(v => !v)}><span aria-hidden="true">{mobileNavOpen ? '×' : '☰'}</span></button><div><span className="crumb">Vet med / </span><b>{section === 'overview' ? 'نظرة عامة' : section === 'owners' ? 'أصحاب الحيوانات' : section === 'cases' ? 'الملفات الطبية' : section === 'audit' ? 'سجل التدقيق' : section === 'users' ? 'المستخدمون والصلاحيات' : section === 'inventory' ? 'المخزون والأدوية' : section === 'backups' ? 'النسخ الاحتياطي والاستعادة' : section === 'settings' ? 'إعدادات العيادة' : 'المالية'}</b></div><div className="top-meta"><span className={serverOnline ? "status-dot" : "status-dot offline"}></span> {serverOnline ? "متصل بالخادم المحلي" : "الخادم المحلي غير متصل"} <span className="top-divider"></span><span>{new Date().toLocaleDateString('ar-EG')}</span></div></header>
      <div className="content">
        {error && <ErrorNotice>{error}</ErrorNotice>}
        <div className="page-transition" key={section}>
        {section === 'overview' && <>
          <div className="page-heading"><div><p className="eyebrow">CLINIC OVERVIEW</p><h1>مرحبًا، {user.full_name.split(' ')[0]}</h1><p className="muted">ملخص سريع لحركة العيادة والملفات المسجلة.</p></div>{can('owners.create') && <button type="button" className="primary" onClick={() => {navigate('owners'); setShowOwnerForm(true);}}>＋ إضافة مالك جديد</button>}</div>
          <div className="stats-grid"><div className="stat-card"><span>إجمالي المالكين الظاهرين</span><strong>{owners.length}</strong><small>حسب صلاحيات حسابك</small></div><div className="stat-card"><span>حالة النظام</span><strong className={serverOnline ? "online-text" : "offline-text"}>{serverOnline ? "متصل" : "غير متصل"}</strong><small>{serverOnline ? "API المحلي يستجيب" : "تعذر الوصول إلى API"}</small></div><div className="stat-card"><span>نوع التشغيل</span><strong>LAN</strong><small>لا يحتاج إنترنت للتشغيل المحلي</small></div></div>
          {can('owners.view') ? <section className="panel"><div className="panel-heading"><div><h2>أحدث ملفات المالكين</h2><p className="muted">انتقل إلى ملف المالك لعرض الحيوانات المرتبطة به.</p></div><div className="heading-actions"><button type="button" className="secondary" onClick={() => void refreshOwners()} disabled={ownersLoading}>{ownersLoading ? 'جارٍ التحديث…' : 'تحديث ↻'}</button><button type="button" className="text-button" onClick={() => navigate('owners')}>عرض الكل ←</button></div></div>{ownersLoading ? <div className="timeline-loading"><span className="loading-spinner"/> جاري تحميل المالكين…</div> : <OwnerTable owners={owners.slice(0,6)} onOpen={openOwner}/>}</section> : <section className="panel"><p className="muted">لا يملك حسابك صلاحية عرض ملفات المالكين. اطلب من المدير منح owners.view عند الحاجة.</p></section>}
        </>}
        {section === 'owners' && <>
          <div className="page-heading"><div><p className="eyebrow">CLIENT DIRECTORY</p><h1>أصحاب الحيوانات</h1><p className="muted">ابحث بالاسم أو رقم الهاتف أو رقم الملف.</p></div>{can('owners.create') && <button type="button" className="primary" onClick={() => setShowOwnerForm(true)}>＋ إضافة مالك</button>}</div>
          <div className="toolbar"><div className="search-field"><span>⌕</span><input value={query} onChange={e => setQuery(e.target.value)} placeholder="ابحث عن مالك أو رقم ملف أو هاتف…" /></div><span className="result-count">{owners.length} نتيجة</span><button type="button" className="secondary" onClick={() => void refreshOwners()} disabled={ownersLoading}>{ownersLoading ? 'جارٍ التحديث…' : 'تحديث ↻'}</button></div>
          <section className="panel">{ownersLoading ? <div className="timeline-loading"><span className="loading-spinner"/> جاري تحميل المالكين…</div> : <OwnerTable owners={owners} onOpen={openOwner}/>}</section>
        </>}
        {section === 'cases' && <>
          <div className="page-heading"><div className="owner-profile-heading">{selectedOwner && <div className="owner-profile-photo">{ownerPhotoUrl ? <img src={ownerPhotoUrl} alt={`صورة ${selectedOwner.full_name}`}/> : <span>{selectedOwner.full_name.slice(0,1)}</span>}</div>}<div><p className="eyebrow">MEDICAL RECORDS</p><h1>{selectedOwner ? selectedOwner.full_name : 'الملفات الطبية'}</h1><p className="muted">{selectedOwner ? `${selectedOwner.owner_code} · ${selectedOwner.phone}` : 'اختر مالكًا من دليل أصحاب الحيوانات لفتح ملفه.'}</p></div></div>{selectedOwner && <div className="heading-actions">{can('owners.edit') && <><button type="button" className="secondary" onClick={() => setShowOwnerEdit(true)}>تعديل بيانات المالك</button><PhotoPicker label="صورة المالك" onFile={uploadOwnerPhoto}/></>}{ownerPhotoUrl && can('owners.edit') && can('attachments.delete') && <button type="button" className="danger-outline" onClick={deleteOwnerPhoto} disabled={busy}>حذف الصورة</button>}{can('owners.delete') && <button type="button" className="danger-outline" onClick={archiveCurrentOwner} disabled={busy}>أرشفة المالك</button>}{whatsappUrl(selectedOwner.phone) && <a className="secondary-link" target="_blank" rel="noreferrer" href={whatsappUrl(selectedOwner.phone) || undefined}>فتح WhatsApp ↗</a>}{can('pets.create') && <button type="button" className="primary" onClick={() => setShowPetForm(true)}>＋ إضافة حيوان</button>}</div>}</div>
          {!selectedOwner && <div className="empty-state"><div className="empty-icon">▤</div><h3>لا يوجد ملف محدد</h3><p>افتح دليل أصحاب الحيوانات واختر المالك لعرض ملفه الطبي.</p><button type="button" className="secondary" onClick={() => navigate('owners')}>الذهاب إلى الدليل</button></div>}
          {selectedOwner && <div className="case-layout"><section className="panel pets-panel"><div className="panel-heading"><div><h2>الحيوانات المسجلة</h2><p className="muted">{ownerPets.length} حيوان مرتبط بهذا المالك</p></div></div>
            {ownerPets.length === 0 ? <EmptyState label="لا توجد حيوانات مسجلة لهذا المالك بعد."/> : ownerPets.map(pet => <button type="button" key={pet.id} className={`pet-row ${selectedPet?.id === pet.id ? 'selected' : ''}`} onClick={() => openPet(pet)}><PetPhotoAvatar pet={pet} refresh={petPhotoRefresh}/><div className="pet-meta"><b>{pet.name}</b><span>{pet.species}{pet.breed ? ` · ${pet.breed}` : ''}</span><small>{pet.pet_code}</small></div><span className="chevron">‹</span></button>)}
          </section>
          <section className="panel record-panel">{selectedPet ? <><div className="record-heading"><div className="pet-profile-heading"><PetPhotoAvatar pet={selectedPet} refresh={petPhotoRefresh} large/><div><p className="eyebrow">PATIENT PROFILE · {selectedPet.pet_code}</p><h2>{selectedPet.name}</h2><p className="muted">{selectedPet.species}{selectedPet.breed ? ` · ${selectedPet.breed}` : ''} {selectedPet.sex ? `· ${selectedPet.sex}` : ''}</p></div></div><div className="heading-actions">{can('pets.edit') && <><button type="button" className="secondary" onClick={() => setShowPetEdit(true)}>تعديل بيانات الحيوان</button><PhotoPicker label="صورة الحيوان" onFile={uploadPetPhoto}/></>}{selectedPetPhotoAvailable && can('pets.edit') && can('attachments.delete') && <button type="button" className="danger-outline" onClick={deletePetPhoto} disabled={busy}>حذف الصورة</button>}{can('pets.delete') && <button type="button" className="danger-outline" onClick={archiveCurrentPet} disabled={busy}>أرشفة الملف</button>}{can('reports.print') && <button type="button" className="secondary" onClick={async () => {try { await api.logPetPrint(selectedPet.id); window.print();} catch(e) { setError((e as Error).message); }}}>طباعة / PDF</button>}{can('visits.create') && <button type="button" className="primary" onClick={() => setShowVisitForm(true)}>＋ زيارة جديدة</button>}</div></div><div className="record-facts"><Fact label="النوع" value={selectedPet.species}/><Fact label="السلالة" value={selectedPet.breed || 'غير محدد'}/><Fact label="الجنس" value={selectedPet.sex || 'غير محدد'}/><Fact label="تاريخ الميلاد" value={selectedPet.date_of_birth || 'غير مسجل'}/><Fact label="اللون" value={selectedPet.color || 'غير محدد'}/><Fact label="رقم الشريحة" value={selectedPet.microchip_id || 'غير مسجل'}/><Fact label="الحالة التناسلية" value={selectedPet.reproductive_status || 'غير محددة'}/><Fact label="العلامات المميزة" value={selectedPet.distinguishing_marks || 'لا توجد بيانات'}/></div><div className="print-report-header"><div className="print-brand">{clinicProfile.name}</div>{(clinicProfile.phone || clinicProfile.email || clinicProfile.address || clinicProfile.license_number) && <div className="print-clinic-contact">{clinicProfile.phone && <span>الهاتف: {clinicProfile.phone}</span>}{clinicProfile.email && <span>البريد: {clinicProfile.email}</span>}{clinicProfile.address && <span>العنوان: {clinicProfile.address}</span>}{clinicProfile.license_number && <span>الترخيص: {clinicProfile.license_number}</span>}</div>}<h1>التقرير الطبي للحيوان</h1><p>رقم الملف: {selectedPet.pet_code} · تاريخ الإصدار: {new Date().toLocaleString('ar-EG')}</p><p>المالك: {selectedOwner?.full_name || 'غير متاح'} · الهاتف: {selectedOwner?.phone || 'غير متاح'}</p><p>الحيوان: {selectedPet.name} · النوع: {selectedPet.species} · السلالة: {selectedPet.breed || 'غير محدد'}</p></div>{reportLoading ? <div className="report-loading">جاري تحميل السجل الطبي…</div> : <>
            {can('pets.view') && (can('visits.view') || can('vaccinations.view') || can('followups.view')) && <PatientTimeline petId={selectedPet.id} permissions={permissions} isAdmin={user.is_admin} refreshKey={timelineRefresh}/>}
          {medicalReport?.medical_history && <DataSection title="التاريخ المرضي السابق" subtitle="المعلومات الطبية المستمرة خارج الزيارات"><div className="medical-grid">{Object.entries(medicalReport.medical_history).map(([key,value]) => <Fact key={key} label={medicalFieldLabel(key)} value={formatMedicalValue(value)}/>)}</div></DataSection>}
            {medicalReport?.visits && <DataSection title="الزيارات الطبية" subtitle={`${medicalReport.visits.length} زيارة مسجلة`}><div className="medical-list">{medicalReport.visits.length === 0 ? <EmptyState label="لا توجد زيارات مسجلة حتى الآن."/> : medicalReport.visits.map(v => <article className="medical-card" key={v.id}><div className="medical-card-top"><div><b>{v.chief_complaint}</b><small>{v.visit_code}</small></div><time>{new Date(v.visited_at).toLocaleString('ar-EG')}</time></div>{v.history && <p><strong>التاريخ المرضي:</strong> {v.history}</p>}{v.subjective && <p><strong>Subjective:</strong> {v.subjective}</p>}{v.objective && <p><strong>Objective:</strong> {v.objective}</p>}{v.assessment && <p><strong>التقييم:</strong> {v.assessment}</p>}{v.plan && <p><strong>الخطة العلاجية:</strong> {v.plan}</p>}
                {!!v.vitals?.length && <div className="record-subsection"><b>العلامات الحيوية</b><div className="medical-grid compact-grid">{v.vitals.map((x,i) => <div className="fact" key={x.id || i}><span>الوزن / الحرارة / النبض</span><b>{x.weight_kg ?? '—'} kg · {x.temperature_c ?? '—'} °C · {x.heart_rate_bpm ?? '—'} bpm</b><small>التنفس: {x.respiratory_rate_min ?? '—'} · CRT: {x.crt_seconds ?? '—'} sec · الألم: {x.pain_score ?? '—'}</small></div>)}</div></div>}
                {!!v.diagnoses?.length && <RecordRows title="التشخيصات" rows={v.diagnoses.map(x => `${x.name} — ${x.status}${x.notes ? ` · ${x.notes}` : ''}`)}/>}
                {!!v.prescriptions?.length && <RecordRows title="الأدوية والوصفات" rows={v.prescriptions.map(x => `${x.medication_name}: ${x.dose} · ${x.route} · ${x.frequency} · ${x.duration}${x.instructions ? ` · ${x.instructions}` : ''}`)}/>}
                {!!v.diagnostic_tests?.length && <RecordRows title="الفحوصات" rows={v.diagnostic_tests.map(x => `${x.test_name} — ${x.status}${x.result ? `: ${x.result}` : ''}${x.reference_range ? ` (المرجع: ${x.reference_range})` : ''}`)}/>}
                {!!v.procedures?.length && <RecordRows title="الإجراءات والعمليات" rows={v.procedures.map(x => `${x.procedure_name}${x.surgeon ? ` · الطبيب: ${x.surgeon}` : ''}${x.anesthesia ? ` · التخدير: ${x.anesthesia}` : ''}${x.findings ? ` · النتائج: ${x.findings}` : ''}`)}/>}
                {!!v.anesthesia_records?.length && <div className="record-subsection"><b>سجل التخدير والمراقبة</b>{v.anesthesia_records.map(({record,observations})=><div className="record-row" key={record.id}><p>ASA {record.asa_status || '—'} · الاستحثاث: {record.induction_agent || '—'} · المحافظة: {record.maintenance_agent || '—'} · الإفاقة: {record.recovery_status || '—'}</p>{record.complications && <p>المضاعفات: {record.complications}</p>}{!!observations.length && <div className="medical-grid compact-grid">{observations.map(obs=><div className="fact" key={obs.id}><span>{new Date(obs.recorded_at).toLocaleString('ar-EG')}</span><b>HR {obs.heart_rate_bpm ?? '—'} · RR {obs.respiratory_rate_min ?? '—'} · SpO₂ {obs.spo2_percent ?? '—'}%</b><small>EtCO₂ {obs.etco2_mmhg ?? '—'} · BP {obs.bp_systolic_mmhg ?? '—'}/{obs.bp_diastolic_mmhg ?? '—'} · Temp {obs.temperature_c ?? '—'}°C</small></div>)}</div>}</div>)}</div>}
              </article>)}</div></DataSection>}
            {medicalReport?.vaccinations && <DataSection title="سجل التطعيمات" subtitle={`${medicalReport.vaccinations.length} تطعيم`}><RecordRows rows={medicalReport.vaccinations.map(x => `${x.vaccine_name} · ${new Date(x.administered_at).toLocaleDateString('ar-EG')} · الجرعة: ${x.dose_value ?? '—'} ${x.dose_unit || ''} · الحجم: ${x.volume_ml ?? '—'} ml · الجرعة التالية: ${x.booster_at ? new Date(x.booster_at).toLocaleDateString('ar-EG') : 'غير محدد'}`)}/></DataSection>}
            {medicalReport?.hospitalizations && <DataSection title="الإقامة بالمستشفى" subtitle={`${medicalReport.hospitalizations.length} سجل`}><div className="record-rows">{medicalReport.hospitalizations.length ? medicalReport.hospitalizations.map(x => <div className="record-action-row" key={x.id}><p>{x.reason} · {x.status} · دخول {new Date(x.admitted_at).toLocaleString('ar-EG')}{x.discharged_at ? ` · خروج ${new Date(x.discharged_at).toLocaleString('ar-EG')}` : ''}{x.ward_or_cage ? ` · ${x.ward_or_cage}` : ''}</p>{x.status === 'admitted' && can('hospitalization.edit') && <button type="button" className="text-button" disabled={busy} onClick={() => void dischargeHospitalization(x.id)}>تسجيل الخروج</button>}</div>) : <small>لا توجد سجلات.</small>}</div></DataSection>}
            {medicalReport?.followups && <DataSection title="المتابعات" subtitle={`${medicalReport.followups.length} متابعة`}><RecordRows rows={medicalReport.followups.map(x => `${x.description} · ${new Date(x.due_at).toLocaleString('ar-EG')} · ${x.status}`)}/></DataSection>}
            {medicalReport?.attachments && <DataSection title="المرفقات الطبية" subtitle={`${medicalReport.attachments.length} ملف`}><div className="record-rows">{medicalReport.attachments.length ? medicalReport.attachments.map(x => {
              const previewable = ['image/jpeg','image/png','image/webp','image/gif','application/pdf'].includes(x.content_type.toLowerCase().split(';')[0].trim());
              return <div className="record-action-row" key={x.id}><p>{x.original_name} · {x.content_type} · {(x.size_bytes/1024).toFixed(1)} KB · {new Date(x.uploaded_at).toLocaleDateString('ar-EG')}</p><div className="heading-actions">{can('attachments.view') && previewable && <button type="button" className="text-button" onClick={() => void previewMedicalAttachment(x)} disabled={attachmentPreviewLoading === x.id}>{attachmentPreviewLoading === x.id ? 'جارٍ التحميل…' : 'معاينة'}</button>}<button type="button" className="text-button" onClick={() => void downloadMedicalAttachment(x.id,x.original_name)}>تحميل الملف ↧</button>{can('attachments.delete') && <button type="button" className="text-button danger-text" onClick={() => void deleteMedicalAttachment(x.id)} disabled={busy}>حذف المرفق</button>}</div></div>;
            }) : <small>لا توجد مرفقات.</small>}</div></DataSection>}
            {!medicalReport && visits.length > 0 && <DataSection title="الزيارات الطبية"><RecordRows rows={visits.map(v => `${v.chief_complaint} · ${new Date(v.visited_at).toLocaleString('ar-EG')}`)}/></DataSection>}
          </>}
          {medicalReport && <ClinicalRecordsPanel report={medicalReport} permissions={permissions} isAdmin={user.is_admin} onChanged={async () => { const report = await api.petMedicalReport(selectedPet.id); setMedicalReport(report); setVisits(report.visits || []); setTimelineRefresh(v => v + 1); }}/>} 
          <ClinicalEntryPanel pet={selectedPet} visits={visits} report={medicalReport} permissions={permissions} isAdmin={user.is_admin} onChanged={async () => { if (user.is_admin || permissions.includes('reports.view')) { const report = await api.petMedicalReport(selectedPet.id); setMedicalReport(report); setVisits(report.visits || []); } else if (permissions.includes('visits.view')) { setVisits(await api.visits(selectedPet.id)); } setTimelineRefresh(v => v + 1); }}/>
          </> : <EmptyState label="اختر حيوانًا من القائمة لعرض تاريخه الطبي."/>}</section></div>}
        </>}
        {section === 'users' && <><div className="page-heading"><div><p className="eyebrow">TEAM & PERMISSIONS</p><h1>المستخدمون والصلاحيات</h1><p className="muted">تحكم في كل صلاحية بصورة مستقلة لكل مستخدم.</p></div></div><UsersPage isAdmin={user.is_admin} isPrimaryAdmin={user.is_primary_admin} canViewPermissions={user.is_admin || permissions.includes('permissions.view')}/></>}
        {section === 'finance' && <><div className="page-heading"><div><p className="eyebrow">FINANCIAL CONTROL</p><h1>المالية</h1><p className="muted">الفواتير والمدفوعات والمصروفات ودفتر حركة الخزينة.</p></div></div><FinancePage canCreate={can('finance.create')} canPay={can('finance.create')} canRefund={can('finance.manage')} canPrint={can('finance.print')} canCreateExpense={can('expenses.create')} canSetOpeningBalance={can('finance.manage')} canViewInventory={can('inventory.view')} clinicProfile={clinicProfile}/></>}
        {section === 'inventory' && <InventoryPage canCreate={can('inventory.create')} canManage={can('inventory.manage')} canPay={can('finance.create')} canViewFinance={can('finance.view')}/>}
        {section === 'backups' && <BackupPage canCreate={can('backups.create')} canVerify={can('backups.verify')}/>}
        {section === 'settings' && <><div className="page-heading"><div><p className="eyebrow">CLINIC CONFIGURATION</p><h1>إعدادات العيادة</h1><p className="muted">بيانات الهوية التي تظهر في التقارير والإيصالات.</p></div></div><ClinicSettingsPage onSaved={setClinicProfile}/></>}
        {section === 'audit' && canViewAudit && <>
          <div className="page-heading">
            <div><p className="eyebrow">SECURITY & TRACEABILITY</p><h1>سجل التدقيق</h1><p className="muted">{user.is_admin ? (auditLiveConnected ? 'اتصال مباشر: تظهر أنشطة الموظفين فور تسجيلها.' : 'جارٍ الاتصال بسجل نشاط الموظفين المباشر…') : 'أحداث الدخول والتغييرات المسجلة، مع فحص سلامة سلسلة التدقيق.'}</p></div>
            <div className="heading-actions">
              <button type="button" className="secondary" onClick={() => void loadAudit()} disabled={auditLoading}>{auditLoading ? 'جارٍ التحديث…' : 'تحديث السجل ↻'}</button>
              <button type="button" className="primary" onClick={() => void verifyAudit()} disabled={auditLoading}>{auditLoading ? 'جارٍ الفحص…' : 'التحقق من سلامة السجل'}</button>
            </div>
          </div>
          {auditVerification && <div className={auditVerification.valid ? 'inline-success audit-integrity' : 'notice warning audit-integrity'} role="status">
            {auditVerification.valid ? 'سلسلة التدقيق سليمة — لم يتم اكتشاف تعديل أو حذف غير موثق.' : `تحذير: فشل التحقق من سلسلة التدقيق. أول حدث غير سليم: #${auditVerification.first_invalid_event_id ?? 'غير محدد'}.`}
          </div>}
          <section className="panel">
            <div className="panel-heading"><div><h2>{user.is_admin ? 'نشاط الموظفين المباشر' : 'الأحداث المسجلة'}</h2><p className="muted">{auditRows.length} حدثًا في آخر سجل محمّل{user.is_admin ? (auditLiveConnected ? ' · متصل مباشر' : ' · يعيد الاتصال…') : ''}</p></div></div>
            {auditLoading ? <div className="timeline-loading" role="status"><span className="loading-spinner"/> جاري تحميل سجل التدقيق…</div>
              : auditRows.length ? <div className="audit-list">{auditRows.map((row, i) => <div className="audit-row" key={String(row.id || i)}><div className="audit-icon">◷</div><div><b>{String(row.actor_name || row.actor_username || (row.actor_user_id ? `مستخدم #${String(row.actor_user_id)}` : 'النظام'))} · {String(row.action)} · {String(row.entity_type)} #{String(row.entity_id || '-')}</b><p>{String(row.field_name || 'حدث نظام')}</p>{(row.old_value !== null || row.new_value !== null) && <div className="audit-diff"><span>قديم: {formatAuditValue(row.old_value)}</span><span>جديد: {formatAuditValue(row.new_value)}</span></div>}<small>{new Date(String(row.occurred_at)).toLocaleString('ar-EG')} · {String(row.device_id)} · {String(row.ip_address)}</small></div></div>)}</div>
              : <div className="empty-state compact"><div className="empty-icon">◷</div><p>لا توجد أحداث تدقيق متاحة لهذا الحساب.</p></div>}
          </section>
        </>}
        </div>
      </div>
    </main>
    {showOwnerForm && <Modal title="إضافة مالك جديد" onClose={() => setShowOwnerForm(false)}><form className="form-stack" onSubmit={addOwner}><label>اسم المالك<input name="full_name" required minLength={2}/></label><label>رقم الهاتف<input name="phone" required placeholder="01xxxxxxxxx"/></label><label>البريد الإلكتروني<input name="email" type="email"/></label><label>العنوان<textarea name="address" rows={2}/></label><button type="submit" className="primary full" disabled={busy}>{busy ? 'جارٍ الحفظ…' : 'حفظ المالك'}</button></form></Modal>}
    {showOwnerEdit && selectedOwner && <Modal title={`تعديل بيانات المالك — ${selectedOwner.owner_code}`} onClose={() => setShowOwnerEdit(false)}><form className="form-stack" onSubmit={editOwner}><label>اسم المالك<input name="full_name" required minLength={2} defaultValue={selectedOwner.full_name}/></label><label>رقم الهاتف<input name="phone" required minLength={5} defaultValue={selectedOwner.phone}/></label><label>البريد الإلكتروني<input name="email" type="email" defaultValue={selectedOwner.email || ''}/></label><label>العنوان<textarea name="address" rows={2} defaultValue={selectedOwner.address || ''}/></label><label>ملاحظات<textarea name="notes" rows={2} defaultValue={selectedOwner.notes || ''}/></label><button type="submit" className="primary full" disabled={busy}>{busy ? 'جارٍ الحفظ…' : 'حفظ التعديلات'}</button></form></Modal>}
    {showPetForm && <Modal title="إضافة حيوان" onClose={() => setShowPetForm(false)}><form className="form-stack" onSubmit={addPet}><label>اسم الحيوان<input name="name" required/></label><label>النوع / Species<input name="species" required minLength={2} placeholder="Dog / Cat / Bird / Horse…"/></label><label>السلالة<input name="breed"/></label><label>الجنس<select name="sex"><option value="">غير محدد</option><option value="Male">ذكر</option><option value="Female">أنثى</option><option value="Unknown">غير معروف</option></select></label><label>تاريخ الميلاد<input name="date_of_birth" type="date"/></label><label>اللون<input name="color"/></label><label>العلامات المميزة<textarea name="distinguishing_marks" rows={2}/></label><label>رقم الشريحة الإلكترونية<input name="microchip_id"/></label><label>الحالة التناسلية<input name="reproductive_status" placeholder="سليم / مخصي / معقم / غير معروف"/></label><button type="submit" className="primary full" disabled={busy}>حفظ الحيوان</button></form></Modal>}
    {showPetEdit && selectedPet && <Modal title={`تعديل ملف الحيوان — ${selectedPet.pet_code}`} onClose={() => setShowPetEdit(false)}><form className="form-stack" onSubmit={editPet}><label>اسم الحيوان<input name="name" required defaultValue={selectedPet.name}/></label><label>النوع / Species<input name="species" required minLength={2} defaultValue={selectedPet.species}/></label><label>السلالة<input name="breed" defaultValue={selectedPet.breed || ''}/></label><label>الجنس<select name="sex" defaultValue={selectedPet.sex || ''}><option value="">غير محدد</option><option value="Male">ذكر</option><option value="Female">أنثى</option><option value="Unknown">غير معروف</option></select></label><label>تاريخ الميلاد<input name="date_of_birth" type="date" defaultValue={selectedPet.date_of_birth || ''}/></label><label>اللون<input name="color" defaultValue={selectedPet.color || ''}/></label><label>العلامات المميزة<textarea name="distinguishing_marks" rows={2} defaultValue={selectedPet.distinguishing_marks || ''}/></label><label>رقم الشريحة الإلكترونية<input name="microchip_id" defaultValue={selectedPet.microchip_id || ''}/></label><label>الحالة التناسلية<input name="reproductive_status" defaultValue={selectedPet.reproductive_status || ''} placeholder="سليم / مخصي / معقم / غير معروف"/></label><button type="submit" className="primary full" disabled={busy}>{busy ? 'جارٍ الحفظ…' : 'حفظ التعديلات'}</button></form></Modal>}
    {attachmentPreview && <Modal title={`معاينة المرفق — ${attachmentPreview.name}`} className="attachment-preview-modal" onClose={() => setAttachmentPreview(null)}><div className="attachment-preview">{attachmentPreview.contentType === 'application/pdf' ? <iframe src={attachmentPreview.url} title={`معاينة ${attachmentPreview.name}`} /> : <img src={attachmentPreview.url} alt={attachmentPreview.name}/>}</div></Modal>}
    {showVisitForm && <Modal title={`زيارة جديدة — ${selectedPet?.name || ''}`} onClose={() => setShowVisitForm(false)}><form className="form-stack" onSubmit={addVisit}><label>الشكوى الرئيسية<input name="chief_complaint" required/></label><label>التاريخ المرضي<textarea name="history" rows={3}/></label><label>Subjective — التاريخ من وجهة نظر المالك<textarea name="subjective" rows={2}/></label><label>Objective — الملاحظات والفحص الموضوعي<textarea name="objective" rows={2}/></label><label>Assessment — التقييم السريري<textarea name="assessment" rows={2}/></label><label>Plan — الخطة<textarea name="plan" rows={2}/></label><button type="submit" className="primary full" disabled={busy}>{busy ? 'جارٍ حفظ الزيارة…' : 'حفظ الزيارة'}</button></form></Modal>}
  </div>;
}

function PhotoPicker({ label, onFile }: {label:string; onFile:(file:File)=>void}) {
  return <label className="photo-picker"><span>＋ {label}</span><input type="file" accept="image/jpeg,image/png,image/webp" onChange={event => { const file=event.currentTarget.files?.[0]; if(file) onFile(file); event.currentTarget.value=''; }}/></label>;
}

function PetPhotoAvatar({ pet, refresh, large=false }: {pet:Pet; refresh:number; large?:boolean}) {
  const [photo, setPhoto] = useState<string | null>(null);
  useEffect(() => {
    let cancelled=false; let url:string|null=null; setPhoto(null);
    api.petPhoto(pet.id).then(blob => { url=URL.createObjectURL(blob); if(cancelled) URL.revokeObjectURL(url); else setPhoto(url); }).catch(() => { if(!cancelled) setPhoto(null); });
    return () => { cancelled=true; if(url) URL.revokeObjectURL(url); };
  }, [pet.id, refresh]);
  const cat = pet.species.toLowerCase().includes('cat') || pet.species.includes('قط');
  return <div className={`pet-avatar ${large?'large':''}`}>{photo ? <img src={photo} alt={`صورة ${pet.name}`}/> : cat ? '🐈' : '🐾'}</div>;
}

function OwnerTable({ owners, onOpen }: {owners: Owner[]; onOpen: (owner: Owner) => void}) {
  if (!owners.length) return <EmptyState label="لا توجد سجلات مطابقة."/>;
  return <div className="table-wrap"><table><thead><tr><th>المالك</th><th>رقم الملف</th><th>رقم الهاتف</th><th>تاريخ التسجيل</th><th></th></tr></thead><tbody>{owners.map(o => <tr key={o.id}><td><div className="owner-cell"><div className="avatar pale">{o.full_name.slice(0,1)}</div><b>{o.full_name}</b></div></td><td><span className="code-pill">{o.owner_code}</span></td><td dir="ltr" className="phone-cell">{o.phone}</td><td>{new Date(o.created_at).toLocaleDateString('ar-EG')}</td><td><button type="button" className="row-open" aria-label={`فتح ملف ${o.full_name}`} onClick={() => onOpen(o)}>فتح ‹</button></td></tr>)}</tbody></table></div>;
}
function formatAuditValue(value: unknown): string { if (value === null || value === undefined) return '—'; if (typeof value !== 'string') return JSON.stringify(value); try { return JSON.stringify(JSON.parse(value)); } catch { return value; } }
function whatsappUrl(phone: string): string | null { const digits = phone.replace(/\D/g, ''); const normalized = digits.startsWith('00') ? digits.slice(2) : digits.startsWith('0') ? `20${digits.slice(1)}` : digits; return normalized.length >= 8 && normalized.length <= 15 ? `https://wa.me/${normalized}` : null; }
function medicalFieldLabel(key: string) { const labels: Record<string,string> = {allergies:'الحساسية', chronic_conditions:'الأمراض المزمنة', previous_diseases:'الأمراض السابقة', surgeries:'العمليات السابقة', injuries:'الإصابات', current_medications:'الأدوية الحالية', previous_medications:'الأدوية السابقة', poisoning_history:'تاريخ التسمم', diet:'النظام الغذائي', parasite_control:'مكافحة الطفيليات', vaccination_summary:'ملخص التطعيمات', notes:'ملاحظات'}; return labels[key] || key; }
function formatMedicalValue(value: unknown): string { if (value == null || value === '') return 'غير مسجل'; if (Array.isArray(value)) return value.length ? value.map(String).join('، ') : 'لا يوجد'; if (typeof value === 'object') return JSON.stringify(value); return String(value); }
function DataSection({ title, subtitle, children }: {title:string; subtitle?:string; children:ReactNode}) { return <section className="data-section"><div className="data-section-heading"><div><h3>{title}</h3>{subtitle && <p>{subtitle}</p>}</div></div>{children}</section>; }
function RecordRows({ title, rows }: {title?:string; rows:string[]}) { return <div className="record-rows">{title && <b>{title}</b>}{rows.length ? rows.map((row,i) => <p key={i}>• {row}</p>) : <small>لا توجد سجلات.</small>}</div>; }
function EmptyState({ label }: {label: string}) { return <div className="empty-state compact"><div className="empty-icon">⌕</div><p>{label}</p></div>; }
function Fact({ label, value }: {label: string; value: string}) { return <div className="fact"><span>{label}</span><b>{value}</b></div>; }
function Modal({ title, onClose, children, className = '' }: {title: string; onClose: () => void; children: ReactNode; className?:string}) {
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose(); };
    window.addEventListener('keydown',handleKeyDown);
    return () => window.removeEventListener('keydown',handleKeyDown);
  },[onClose]);
  return <div className="modal-backdrop"><section className={`modal ${className}`} role="dialog" aria-modal="true" aria-label={title}><div className="modal-heading"><h2>{title}</h2><button type="button" onClick={onClose} aria-label="إغلاق">×</button></div>{children}</section></div>;
}
