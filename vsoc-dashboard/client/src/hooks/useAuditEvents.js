import { useCallback, useEffect, useState } from 'react';
import { apiService } from '../services/api';

export function useAuditEvents(pollInterval = 5000) {
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    try {
      const rows = await apiService.fetchAuditEvents(50);
      setEvents(rows);
      setError('');
    } catch (err) {
      setError(err.message || 'Could not load security audit events.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, pollInterval);
    return () => clearInterval(timer);
  }, [refresh, pollInterval]);

  return { events, loading, error, refresh };
}
