import React from 'react';
import { RefreshCw, ShieldCheck, ShieldAlert, Clock } from 'lucide-react';

const AuditTrail = ({ events, loading, error, onRefresh }) => {
  const formatTime = (timestamp) => {
    if (!timestamp) return 'Time unavailable';
    const date = new Date(timestamp);
    return Number.isNaN(date.getTime()) ? timestamp : date.toLocaleString();
  };

  return (
    <section className="audit-trail">
      <header className="audit-trail-header">
        <div>
          <h2>Security audit trail</h2>
          <p>Persisted PUF handshake and CRP lifecycle events</p>
        </div>
        <button className="btn btn-secondary" onClick={onRefresh} disabled={loading}>
          <RefreshCw size={15} /> Refresh
        </button>
      </header>

      {error && <div className="audit-error" role="alert">{error}</div>}
      {!error && loading && events.length === 0 && <p className="audit-empty">Loading audit events…</p>}
      {!error && !loading && events.length === 0 && <p className="audit-empty">No security events recorded yet. Run a PUF check from Fleet Management.</p>}

      <div className="audit-event-list">
        {events.map((event) => {
          const failed = event.eventType?.includes('FAILURE');
          return (
            <article className="audit-event" key={event.id ?? `${event.vehicleId}-${event.timestamp}`}>
              <div className={`audit-event-icon ${failed ? 'failed' : 'passed'}`}>
                {failed ? <ShieldAlert size={17} /> : <ShieldCheck size={17} />}
              </div>
              <div className="audit-event-content">
                <div className="audit-event-heading">
                  <strong>{event.eventType?.replaceAll('_', ' ') || 'SECURITY EVENT'}</strong>
                  <span>Vehicle #{event.vehicleId}</span>
                </div>
                <p>{event.details || 'No additional details recorded.'}</p>
                <div className="audit-event-meta">
                  <span><Clock size={13} /> {formatTime(event.timestamp)}</span>
                  {event.id != null && <span>Audit ID {event.id}</span>}
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
};

export default AuditTrail;
