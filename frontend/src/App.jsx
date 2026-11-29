// Routes: every user route goes through the HunarCareerCoach shell.
// /admin is a SEPARATE page (AdminPage, Fix 4) — never a shell tab.
// /pin shows the shell's PIN screen; /login shows its AuthGateway.
// /llm-providers redirects to the LLM Providers tab of the admin page.

import React from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import HunarCareerCoach from "./components/HunarCareerCoach.jsx";
import AdminLoginPage from "./pages/AdminLoginPage.jsx";
import AdminPage from "./pages/AdminPage.jsx";

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<HunarCareerCoach />} />
        <Route path="/home" element={<HunarCareerCoach />} />
        <Route path="/today" element={<HunarCareerCoach />} />
        <Route path="/roadmap" element={<HunarCareerCoach />} />
        <Route path="/dashboard" element={<HunarCareerCoach />} />
        <Route path="/settings" element={<HunarCareerCoach />} />
        <Route path="/pin" element={<HunarCareerCoach />} />
        <Route path="/login" element={<HunarCareerCoach />} />
        <Route path="/admin/login" element={<AdminLoginPage />} />
        <Route path="/admin" element={<AdminPage />} />
        <Route
          path="/llm-providers"
          element={<Navigate to="/admin?tab=llm-providers" replace />}
        />
        <Route path="*" element={<Navigate to="/" replace />} />
        // replace (shorthand for replace={true}) tells React Router to replace
        the current entry in the browser's history stack instead of adding a new
        one.
      </Routes>
    </BrowserRouter>
  );
}
