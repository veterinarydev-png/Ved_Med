import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from './api';
import type { PatientTimelineItem } from './types';

type Filter = 'all' | PatientTimelineItem['type'];

const labels: Record<PatientTimelineItem['type'], string> = {
  visit: 'زيارة',
  vaccination: 'تطعيم',
  followup: 'متابعة',
};

const descriptions: Record<PatientTimelineItem['type'], string> = {
  visit: 'سجل زيارة طبية',
  vaccination: 'جرعة تطعيم مسجلة',
  followup: 'موعد متابعة',
};

export default function PatientTimeline({ petId, permissions, isAdmin, refreshKey = 0 }: {
  petId: number;
  permissions: string[];
  isAdmin: boolean;
  refreshKey?: number;
}) {
  const [items, setItems] = useState<PatientTimelineItem[]>([]);
  const [filter, setFilter] = useState<Filter>('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const canSee = (key: string) => isAdmin || permissions.includes(key);
  const visibleTypes = useMemo(() => ([
    ...(canSee('visits.view') ? ['visit' as const] : []),
    ...(canSee('vaccinations.view') ? ['vaccination' as const] : []),
    ...(canSee('followups.view') ? ['followup' as const] : []),
  ]), [isAdmin, permissions]);

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    setError('');
    try {
      setItems(await api.petTimeline(petId));
    } catch (e) {
      setError((e as Error).message || 'تعذر تحميل الخط الزمني.');
    } finally {
      setLoading(false);
    }
  }, [petId]);

  useEffect(() => {
    setFilter('all');
    void load();
  }, [load, refreshKey]);

  const filtered = useMemo(
    () => items.filter(item => filter === 'all' || item.type === filter),
    [items, filter],
  );

  return <section className="panel patient-timeline-panel" aria-label="الخط الزمني للحيوان">
    <div className="panel-heading timeline-heading">
      <div>
        <h3>الخط الزمني للحيوان</h3>
        <p className="muted">الزيارات والتطعيمات والمتابعات بترتيب زمني، وفق صلاحيات حسابك.</p>
      </div>
      <button type="button" className="secondary" onClick={() => void load()} disabled={loading}>
        {loading ? 'جارٍ التحديث…' : 'تحديث الخط الزمني ↻'}
      </button>
    </div>

    <div className="timeline-filters" role="group" aria-label="تصفية أحداث الخط الزمني">
      <button type="button" className={filter === 'all' ? 'active' : ''} aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>الكل</button>
      {visibleTypes.map(type => <button type="button" key={type} className={filter === type ? 'active' : ''} aria-pressed={filter === type} onClick={() => setFilter(type)}>{labels[type]}</button>)}
    </div>

    {error && <div className="notice error" role="alert">{error}</div>}
    {loading ? <div className="timeline-loading" role="status"><span className="loading-spinner"/> جاري تحميل الأحداث الطبية…</div>
      : filtered.length ? <ol className="timeline-list" aria-live="polite">
        {filtered.map(item => <li className={`timeline-item timeline-${item.type}`} key={`${item.type}-${item.id}`}>
          <span className="timeline-marker" aria-hidden="true">{item.type === 'visit' ? '✚' : item.type === 'vaccination' ? '💉' : '◷'}</span>
          <div className="timeline-card">
            <div className="timeline-card-meta">
              <span className={`timeline-kind timeline-kind-${item.type}`}>{labels[item.type]}</span>
              <time dateTime={item.at}>{new Date(item.at).toLocaleString('ar-EG')}</time>
            </div>
            <strong>{item.title}</strong>
            <small>{item.code || item.status || descriptions[item.type]}</small>
          </div>
        </li>)}
      </ol>
      : <div className="empty-state compact"><div className="empty-icon">◷</div><p>{items.length ? 'لا توجد أحداث في هذا التصنيف.' : 'لا توجد زيارات أو تطعيمات أو متابعات مسجلة بعد.'}</p></div>}
    <div className="timeline-footer"><span>{filtered.length} من {items.length} حدث</span><span>آخر البيانات المتاحة من الخادم</span></div>
  </section>;
}
