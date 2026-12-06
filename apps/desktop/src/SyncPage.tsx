import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from './api';
import type { SyncInboxEvent, SyncPeer, SyncPeersSnapshot, SyncStatusSnapshot } from './types';

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const statusLabels: Record<string,string> = {
  received: 'مستلم — لم يُطبّق',
  applied: 'طُبّق',
  conflict: 'تعارض',
  rejected: 'مرفوض',
};

function dateLabel(value:string|null|undefined) {
  if (!value) return 'لم يتصل بعد';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? 'غير متاح' : parsed.toLocaleString('ar-EG');
}

export default function SyncPage({canManage}:{canManage:boolean}) {
  const [status,setStatus] = useState<SyncStatusSnapshot|null>(null);
  const [peers,setPeers] = useState<SyncPeer[]>([]);
  const [inbox,setInbox] = useState<SyncInboxEvent[]>([]);
  const [loading,setLoading] = useState(true);
  const [saving,setSaving] = useState(false);
  const [error,setError] = useState('');
  const [message,setMessage] = useState('');
  const [peerNodeUid,setPeerNodeUid] = useState('');
  const [displayName,setDisplayName] = useState('');
  const [allowPush,setAllowPush] = useState(true);
  const [allowPull,setAllowPull] = useState(true);
  const [oneTimeToken,setOneTimeToken] = useState('');
  const [connectionPeerUid,setConnectionPeerUid] = useState('');
  const [remoteBaseUrl,setRemoteBaseUrl] = useState('');
  const [remoteToken,setRemoteToken] = useState('');


  async function load() {
    setLoading(true); setError('');
    try {
      const [nextStatus,nextPeers,nextInbox] = await Promise.all([
        api.syncStatus(), api.syncPeers(), api.syncInbox(),
      ]);
      setStatus(nextStatus);
      setPeers(nextPeers.peers);
      setInbox(nextInbox);
    } catch(e) {
      setError((e as Error).message || 'تعذر تحميل بيانات المزامنة.');
    } finally {
      setLoading(false);
    }
  }
  useEffect(()=>{ void load(); },[]);

  async function createPeer(event:FormEvent) {
    event.preventDefault(); setError(''); setMessage(''); setOneTimeToken('');
    if (!UUID_PATTERN.test(peerNodeUid.trim())) { setError('أدخل معرّف العقدة UUID الصحيح للطرف الآخر.'); return; }
    if (!displayName.trim()) { setError('أدخل اسمًا واضحًا للطرف الآخر.'); return; }
    if (!allowPush && !allowPull) { setError('فعّل اتجاهًا واحدًا على الأقل.'); return; }
    setSaving(true);
    try {
      const created = await api.createSyncPeer({
        peer_node_uid:peerNodeUid.trim(),
        display_name:displayName.trim(),
        allow_push:allowPush,
        allow_pull:allowPull,
      });
      setOneTimeToken(created.token);
      setMessage('تم إنشاء اعتماد الطرف. التوكن يظهر مرة واحدة فقط؛ انسخه واحفظه في إعداد آمن للطرف المقابل.');
      setPeerNodeUid(''); setDisplayName(''); setAllowPush(true); setAllowPull(true);
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  function editConnection(peer:SyncPeer) {
    setConnectionPeerUid(peer.peer_node_uid);
    setRemoteBaseUrl(peer.remote_base_url || '');
    setRemoteToken('');
    setError('');
    setMessage('');
  }

  async function saveConnection(event:FormEvent) {
    event.preventDefault();
    if (!canManage || !connectionPeerUid) return;
    if (!remoteBaseUrl.trim() || !remoteToken.trim()) {
      setError('أدخل عنوان HTTPS والتوكن الذي أصدره الطرف الآخر لهذه العقدة.');
      return;
    }
    setSaving(true); setError(''); setMessage('');
    try {
      await api.configureSyncPeerConnection(connectionPeerUid,{
        remote_base_url:remoteBaseUrl.trim(),
        outbound_token:remoteToken.trim(),
      });
      setRemoteToken('');
      setMessage('تم حفظ عنوان الطرف وتشفير التوكن داخل قاعدة البيانات. هذا لا يشغّل النقل التلقائي بعد.');
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  async function clearConnection(peer:SyncPeer) {
    if (!canManage || !peer.connection_configured || !window.confirm(`مسح بيانات الاتصال المحفوظة للطرف ${peer.display_name}؟`)) return;
    setSaving(true); setError(''); setMessage('');
    try {
      await api.clearSyncPeerConnection(peer.peer_node_uid);
      if (connectionPeerUid === peer.peer_node_uid) {
        setRemoteBaseUrl('');
        setRemoteToken('');
      }
      setMessage('تم حذف عنوان الاتصال والتوكن المشفر.');
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }


  async function toggleTransport(peer:SyncPeer, enabled:boolean) {
    if (!canManage) return;
    if (enabled && !window.confirm(
      'تفعيل النقل التلقائي إلى ' + peer.display_name + '؟ سيتم إرسال أحداث البيانات إلى خادم الطرف الآخر، وستُحفظ هناك في Inbox فقط دون تطبيقها على سجلات العيادة.'
    )) return;
    setSaving(true); setError(''); setMessage('');
    try {
      await api.setSyncPeerTransport(peer.peer_node_uid, enabled);
      setMessage(enabled
        ? 'تم تفعيل النقل الدوري. سيبدأ إرسال الدفعات تلقائيًا، وتظل الأحداث الواردة غير مطبقة.'
        : 'تم إيقاف النقل التلقائي لهذا الطرف.');
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  async function rotateToken(peer:SyncPeer) {
    if (!canManage || !window.confirm(`تدوير مفتاح اتصال ${peer.display_name}؟ المفتاح السابق سيتوقف فورًا.`)) return;
    setSaving(true); setError(''); setMessage(''); setOneTimeToken('');
    try {
      const result = await api.rotateSyncPeerToken(peer.peer_node_uid);
      setOneTimeToken(result.token);
      setMessage('تم تدوير المفتاح. المفتاح الجديد يظهر مرة واحدة، ويجب تحديث الطرف المقابل به.');
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  async function deactivatePeer(peer:SyncPeer) {
    if (!canManage || !window.confirm(`إيقاف اتصال ${peer.display_name}؟`)) return;
    setSaving(true); setError(''); setMessage(''); setOneTimeToken('');
    try {
      await api.deactivateSyncPeer(peer.peer_node_uid);
      setMessage('تم تعطيل الطرف وإبطال مفتاحه.');
      await load();
    } catch(e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  async function copyText(value:string,label:string) {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('clipboard unavailable');
      await navigator.clipboard.writeText(value);
      setMessage(`تم نسخ ${label}.`);
    } catch {
      setMessage(`تعذر النسخ التلقائي. حدّد النص وانسخه يدويًا: ${label}.`);
    }
  }

  return <>
    {error && <div className="notice error" role="alert">{error}</div>}
    {message && <div className="inline-success" role="status">{message}</div>}
    <div className="page-heading">
      <div><p className="eyebrow">LOCAL / CLOUD PEER REGISTRY</p><h1>المزامنة والأجهزة</h1><p className="muted">إدارة هوية هذه القاعدة والأطراف الموثوقة وطابور الأحداث الواردة.</p></div>
      <button type="button" className="secondary" onClick={()=>void load()} disabled={loading || saving}>{loading?'جارٍ التحديث…':'تحديث ↻'}</button>
    </div>

    <div className="notice" role="note">
      هذه الصفحة لا تفعّل وضع Hybrid ولا تنقل البيانات تلقائيًا. واجهة النقل الدوري وتطبيق الأحداث وحل التعارضات لم تكتمل بعد؛ الأحداث الواردة تظل محفوظة في الطابور ولا تُطبّق على سجلات العيادة.
    </div>

    <section className="panel">
      <div className="panel-heading"><div><h2>هوية قاعدة البيانات الحالية</h2><p className="muted">كل خادم Local أو Cloud له معرّف مستقل.</p></div><span className="status-pill">عقدة واحدة</span></div>
      {loading && !status ? <div className="timeline-loading">جارٍ تحميل هوية العقدة…</div> : status ? <>
        <p className="muted">اسم العقدة: {status.node_name}</p>
        <div className="owner-cell" style={{marginTop:10,gap:10,flexWrap:'wrap'}}>
          <code className="code-pill" dir="ltr">{status.node_uid}</code>
          <button type="button" className="text-button" onClick={()=>void copyText(status.node_uid,'معرّف العقدة')}>نسخ المعرّف</button>
        </div>
        <small className="muted">تاريخ إنشاء الهوية: {dateLabel(status.created_at)}</small>
      </> : <div className="empty-state compact"><p>لا توجد بيانات عقدة.</p></div>}
    </section>

    <div className="stats-grid">
      <div className="stat-card"><span>أحداث صادرة لم تُنشر</span><strong>{status?.outbox_pending ?? '—'}</strong><small>تبقى في قاعدة البيانات حتى تشغيل عامل النقل</small></div>
      <div className="stat-card"><span>أحداث واردة قيد المراجعة</span><strong>{status?.inbox_counts.received ?? '—'}</strong><small>مستلمة فقط ولا تُطبّق تلقائيًا</small></div>
      <div className="stat-card"><span>تعارضات مفتوحة</span><strong>{status?.open_conflicts ?? '—'}</strong><small>السجل يعرض العدد فقط؛ أدوات الحل لم تكتمل</small></div>
    </div>

    <section className="panel">
      <div className="panel-heading"><div><h2>الأجهزة والخوادم الموثوقة</h2><p className="muted">{status?.active_peer_count ?? 0} نشط من أصل {status?.peer_count ?? 0}</p></div></div>
      {canManage && <form className="form-stack" onSubmit={createPeer}>
        <div className="form-stack" style={{gridTemplateColumns:'repeat(auto-fit,minmax(220px,1fr))'}}>
          <label>اسم الطرف الآخر<input value={displayName} onChange={e=>setDisplayName(e.target.value)} placeholder="مثال: جهاز العيادة المحلي"/></label>
          <label>معرّف العقدة للطرف الآخر<input dir="ltr" value={peerNodeUid} onChange={e=>setPeerNodeUid(e.target.value)} placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"/></label>
        </div>
        <div className="permission-switches">
          <label className="permission-switch"><span>السماح للطرف بإرسال أحداث إلى هذا الخادم</span><input type="checkbox" checked={allowPush} onChange={e=>setAllowPush(e.target.checked)}/><i/></label>
          <label className="permission-switch"><span>السماح للطرف بسحب أحداث من هذا الخادم</span><input type="checkbox" checked={allowPull} onChange={e=>setAllowPull(e.target.checked)}/><i/></label>
        </div>
        <button type="submit" className="primary" disabled={saving}>{saving?'جارٍ إنشاء الاعتماد…':'＋ إضافة طرف موثوق'}</button>
      </form>}
      {peers.length ? <div className="table-wrap" style={{marginTop:18}}><table><thead><tr><th>الطرف</th><th>UUID</th><th>الاتجاهات المسموحة</th><th>آخر اتصال وارد</th><th>بيانات الاتصال الصادر</th><th>النقل التلقائي</th><th>الحالة</th>{canManage && <th>إجراءات</th>}</tr></thead><tbody>
        {peers.map(peer=><tr key={peer.peer_node_uid}>
          <td><b>{peer.display_name}</b></td>
          <td><code className="code-pill" dir="ltr">{peer.peer_node_uid}</code></td>
          <td>{[peer.allow_push?'إرسال':'',peer.allow_pull?'سحب':''].filter(Boolean).join(' + ') || 'لا يوجد'}</td>
          <td>{dateLabel(peer.last_seen_at)}</td>
          <td><span className={peer.connection_configured?'active-pill':'inactive-pill'}>{peer.connection_configured?'محفوظة ومشفرة':'غير مضبوط'}</span>{peer.remote_base_url && <small className="muted" dir="ltr" style={{display:'block'}}>{peer.remote_base_url}</small>}</td>
          <td><span className={peer.transport_enabled?'active-pill':'inactive-pill'}>{peer.transport_enabled?'مفعل':'متوقف'}</span><small className="muted" style={{display:'block'}}>آخر نجاح: {dateLabel(peer.transport_last_success_at)}</small>{peer.transport_last_error && <small className="notice error" style={{display:'block'}}>{peer.transport_last_error}</small>}{peer.transport_enabled && peer.transport_failure_count>0 && <small className="muted" style={{display:'block'}}>إخفاقات متتالية: {peer.transport_failure_count}</small>}</td>
          <td><span className={peer.is_active?'active-pill':'inactive-pill'}>{peer.is_active?'نشط':'معطل'}</span></td>
          {canManage && <td className="table-actions"><button type="button" className="text-button" disabled={saving} onClick={()=>editConnection(peer)}>إعداد الاتصال</button>{peer.connection_configured && peer.allow_pull && peer.is_active && <button type="button" className="text-button" disabled={saving} onClick={()=>void toggleTransport(peer,!peer.transport_enabled)}>{peer.transport_enabled?'إيقاف النقل':'تفعيل النقل'}</button>}<button type="button" className="text-button" disabled={saving} onClick={()=>void rotateToken(peer)}>تدوير المفتاح</button>{peer.connection_configured && <button type="button" className="danger-outline" disabled={saving} onClick={()=>void clearConnection(peer)}>مسح الاتصال</button>}{peer.is_active && <button type="button" className="danger-outline" disabled={saving} onClick={()=>void deactivatePeer(peer)}>تعطيل</button>}</td>}
        </tr>)}
      </tbody></table></div> : <div className="empty-state compact"><p>لا توجد أجهزة أو خوادم موثوقة مسجلة بعد.</p></div>}
    </section>

    {connectionPeerUid && <section className="panel">
      <div className="panel-heading"><div><h2>إعداد الاتصال الصادر</h2><p className="muted">{peers.find(peer=>peer.peer_node_uid===connectionPeerUid)?.display_name || connectionPeerUid}</p></div><span className="status-pill">توكن مشفر</span></div>
      <div className="notice" role="note">
        أدخل التوكن الذي أنشأه الطرف الآخر لهذه العقدة، وليس التوكن الذي أصدرته أنت له. يُحفظ مشفرًا في قاعدة البيانات ولا يُعرض بعد الحفظ. بعد الحفظ، فعّل النقل صراحةً من صف هذا الجهاز.
      </div>
      <form className="form-stack" onSubmit={saveConnection}>
        <label>عنوان API للطرف الآخر<input dir="ltr" type="url" value={remoteBaseUrl} onChange={e=>setRemoteBaseUrl(e.target.value)} placeholder="https://clinic-remote.example:8765" autoComplete="url"/></label>
        <label>التوكن الصادر من الطرف الآخر<textarea dir="ltr" rows={3} value={remoteToken} onChange={e=>setRemoteToken(e.target.value)} placeholder="الصق التوكن الذي يظهر مرة واحدة على الخادم الآخر" autoComplete="off"/></label>
        <div className="toolbar">
          <button type="submit" className="primary" disabled={saving}>{saving?'جارٍ الحفظ…':'حفظ مشفر'}</button>
          <button type="button" className="secondary" disabled={saving} onClick={()=>{setConnectionPeerUid('');setRemoteBaseUrl('');setRemoteToken('');}}>إغلاق</button>
        </div>
      </form>
    </section>}

    {oneTimeToken && <section className="panel">
      <div className="panel-heading"><div><h2>مفتاح اتصال — يظهر مرة واحدة</h2><p className="muted">لن يعرض الخادم هذا المفتاح مرة أخرى؛ خزّنه بطريقة آمنة.</p></div><span className="status-pill">سري</span></div>
      <code dir="ltr" style={{display:'block',whiteSpace:'normal',overflowWrap:'anywhere',padding:12,background:'#f6f9f8',borderRadius:8}}>{oneTimeToken}</code>
      <button type="button" className="secondary" style={{marginTop:10}} onClick={()=>void copyText(oneTimeToken,'مفتاح الاتصال')}>نسخ المفتاح</button>
    </section>}

    <section className="panel">
      <div className="panel-heading"><div><h2>الأحداث الواردة</h2><p className="muted">آخر 100 حدث وارد إلى هذه القاعدة.</p></div><span className="code-pill">{inbox.length} حدث</span></div>
      {inbox.length ? <div className="table-wrap"><table><thead><tr><th>نوع السجل</th><th>معرّف الطرف</th><th>رقم الحدث</th><th>وقت الاستلام</th><th>الحالة</th><th>ملاحظة</th></tr></thead><tbody>
        {inbox.map(item=><tr key={item.event_uid}><td>{item.entity_type}</td><td><code className="code-pill" dir="ltr">{item.source_node_uid}</code></td><td>{item.source_event_id ?? '—'}</td><td>{dateLabel(item.received_at)}</td><td>{statusLabels[item.status] || item.status}</td><td>{item.error || '—'}</td></tr>)}
      </tbody></table></div> : <div className="empty-state compact"><p>لا توجد أحداث واردة محفوظة.</p></div>}
    </section>
  </>;
}
