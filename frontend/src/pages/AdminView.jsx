import React from 'react';
import AdminDashboard from './AdminDashboard.jsx';

export default function AdminView() {
  return (
    <section id="view-admin" className="tab-view flex-1 max-w-6xl w-full mx-auto px-4 md:px-8 py-8 space-y-6">
      <AdminDashboard />
    </section>
  );
}
