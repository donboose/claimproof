import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { ToastProvider } from "./components/Toasts";
import "./index.css";
import { CoordinatorDesk } from "./pages/CoordinatorDesk";
import { DoctorConsole } from "./pages/DoctorConsole";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
    <ToastProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/doctor" element={<DoctorConsole />} />
          <Route path="*" element={<CoordinatorDesk />} />
        </Routes>
      </BrowserRouter>
    </ToastProvider>
    </ErrorBoundary>
  </StrictMode>,
);
