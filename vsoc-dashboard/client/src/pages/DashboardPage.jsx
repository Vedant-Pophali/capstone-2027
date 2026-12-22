import React from 'react';
import TopBar from '../components/layout/TopBar';
import StatsCards from '../components/dashboard/StatsCards';
import ActivityFeed from '../components/dashboard/ActivityFeed';
import AuditTrail from '../components/dashboard/AuditTrail';
import Spinner from '../components/ui/Spinner';
import { useDashboardStats } from '../hooks/useDashboardStats';
import { useAuditEvents } from '../hooks/useAuditEvents';

const DashboardPage = ({ events }) => {
  const { stats, loading } = useDashboardStats(10000);
  const audit = useAuditEvents(5000);

  return (
    <>
      <TopBar title="Dashboard" />
      <div className="page-content">
        {loading ? (
          <Spinner label="Loading dashboard..." />
        ) : (
          <>
            <StatsCards stats={stats} />
            <ActivityFeed events={events} />
            <AuditTrail {...audit} onRefresh={audit.refresh} />
          </>
        )}
      </div>
    </>
  );
};

export default DashboardPage;
