import ToTag from "./pages/ToTag";
import React from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { Toaster } from "./components/ui/sonner";
import { Layout } from "./components/Layout";

// Pages
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Locations from "./pages/Locations";
import LocationDetail from "./pages/LocationDetail";
import DailyLogs from "./pages/DailyLogs";
import NewDailyLog from "./pages/NewDailyLog";
import DailyLogDetail from "./pages/DailyLogDetail";
import OpeningBalances from "./pages/OpeningBalances";
import Reports from "./pages/Reports";
import Users from "./pages/Users";
import Settings from "./pages/Settings";
import Animals from "./pages/Animals";
import TransitionQueue from "./pages/TransitionQueue";
import FarmHealth from "./pages/FarmHealth";
import Reproduction from "./pages/Reproduction";
import CloseCycles from './pages/CloseCycles';
import AnimalDetail from "./pages/AnimalDetail";
import RepeatBreeders from "./pages/RepeatBreeders";

import Reconciliation from "./pages/Reconciliation";
import MortalityDashboard from "./pages/MortalityDashboard";
import DeathList from "./pages/DeathList";
import DeathRecord from "./pages/DeathRecord";
import DeathReviews from "./pages/DeathReviews";
import DeathReview from "./pages/DeathReview";

import ReproductiveStatusBoard from "./pages/ReproductiveStatusBoard";

// Protected Route Component
const ProtectedRoute = ({ children, allowedRoles }) => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return <Navigate to="/" replace />;
  }

  return <Layout>{children}</Layout>;
};

// Public Route Component (redirect if logged in)
const PublicRoute = ({ children }) => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
      </div>
    );
  }

  if (user) {
    return <Navigate to="/" replace />;
  }

  return children;
};

function AppRoutes() {
  return (
    <Routes>
      {/* Public Routes */}
      <Route
        path="/login"
        element={
          <PublicRoute>
            <Login />
          </PublicRoute>
        }
      />

      {/* Protected Routes */}
      <Route
        path="/"
        element={
          <ProtectedRoute>
            <Dashboard />
          </ProtectedRoute>
        }
      />

      <Route
        path="/locations"
        element={
          <ProtectedRoute>
            <Locations />
          </ProtectedRoute>
        }
      />

      <Route
        path="/locations/:id"
        element={
          <ProtectedRoute>
            <LocationDetail />
          </ProtectedRoute>
        }
      />

      <Route
        path="/animals"
        element={
          <ProtectedRoute>
            <Animals />
          </ProtectedRoute>
        }
      />

      <Route
        path="/animals/repeat-breeders"
        element={<ProtectedRoute><RepeatBreeders /></ProtectedRoute>}
      />

      <Route
        path="/animals/transitions"
        element={
          <ProtectedRoute allowedRoles={["admin", "data_entry"]}>
            <TransitionQueue />
          </ProtectedRoute>
        }
      />

      <Route path="/animals/to-tag" element={<ProtectedRoute><ToTag /></ProtectedRoute>} />
      <Route
        path="/animals/:id"
        element={
          <ProtectedRoute>
            <AnimalDetail />
          </ProtectedRoute>
        }
      />

      <Route
        path="/reproduction"
        element={
          <ProtectedRoute>
            <Reproduction />
          </ProtectedRoute>
        }
      />

      <Route
        path="/farm-health"
        element={
          <ProtectedRoute>
            <FarmHealth />
          </ProtectedRoute>
        }
      />

      <Route
        path="/daily-logs"
        element={
          <ProtectedRoute>
            <DailyLogs />
          </ProtectedRoute>
        }
      />

      <Route
        path="/daily-logs/new"
        element={
          <ProtectedRoute allowedRoles={["admin", "data_entry"]}>
            <NewDailyLog />
          </ProtectedRoute>
        }
      />

      <Route
        path="/daily-logs/:id"
        element={
          <ProtectedRoute>
            <DailyLogDetail />
          </ProtectedRoute>
        }
      />

      <Route
        path="/opening-balances"
        element={
          <ProtectedRoute allowedRoles={["admin"]}>
            <OpeningBalances />
          </ProtectedRoute>
        }
      />

      <Route
        path="/reports"
        element={
          <ProtectedRoute>
            <Reports />
          </ProtectedRoute>
        }
      />

      <Route
        path="/admin/users"
        element={
          <ProtectedRoute allowedRoles={["admin"]}>
            <Users />
          </ProtectedRoute>
        }
      />

      <Route
        path="/settings"
        element={
          <ProtectedRoute allowedRoles={["admin"]}>
            <Settings />
          </ProtectedRoute>
        }
      />

      <Route path="/reconciliation" element={<ProtectedRoute><Reconciliation /></ProtectedRoute>} />

      <Route path="/reports/mortality" element={<ProtectedRoute><MortalityDashboard /></ProtectedRoute>} />
      <Route path="/deaths" element={<ProtectedRoute><DeathList /></ProtectedRoute>} />
      <Route path="/deaths/:id" element={<ProtectedRoute><DeathRecord /></ProtectedRoute>} />
      <Route path="/death-reviews" element={<ProtectedRoute><DeathReviews /></ProtectedRoute>} />
      <Route path="/death-reviews/:id" element={<ProtectedRoute><DeathReview /></ProtectedRoute>} />

      <Route path="/reproduction/status" element={<ProtectedRoute><ReproductiveStatusBoard /></ProtectedRoute>} />
      <Route path="/reproduction/close-cycles" element={<ProtectedRoute allowedRoles={["admin"]}><CloseCycles /></ProtectedRoute>} />
      <Route path="/repeat-breeders" element={<Navigate to="/animals/repeat-breeders" replace />} />
      <Route path="/mortality" element={<Navigate to="/reports/mortality" replace />} />
      <Route path="/users" element={<Navigate to="/admin/users" replace />} />

      {/* Catch all - redirect to dashboard */}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppRoutes />
        <Toaster position="top-right" richColors />
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
