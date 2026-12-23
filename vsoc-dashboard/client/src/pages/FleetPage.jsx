import React, { useState } from 'react';
import TopBar from '../components/layout/TopBar';
import FleetTable from '../components/fleet/FleetTable';
import AddVehicleModal from '../components/fleet/AddVehicleModal';
import AuditTrail from '../components/dashboard/AuditTrail';
import { useAuditEvents } from '../hooks/useAuditEvents';

const FleetPage = ({ vehicles, loading, error, onRefresh, onVehicleCreated }) => {
  const [showAddModal, setShowAddModal] = useState(false);
  const audit = useAuditEvents(5000);

  return (
    <>
      <TopBar title="Fleet Management" />
      <div className="page-content">
        <FleetTable
          vehicles={vehicles}
          loading={loading}
          error={error}
          onRefresh={onRefresh}
          onOpenAddModal={() => setShowAddModal(true)}
        />

        <AddVehicleModal
          isOpen={showAddModal}
          onClose={() => setShowAddModal(false)}
          onSuccess={onVehicleCreated}
        />
        <AuditTrail {...audit} onRefresh={audit.refresh} />
      </div>
    </>
  );
};

export default FleetPage;
