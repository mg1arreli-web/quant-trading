import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Layout } from "./components/Layout";
import { OverviewPage } from "./pages/OverviewPage";
import { StrategyPage } from "./pages/StrategyPage";
import { EvidencePage } from "./pages/EvidencePage";
import { CatalogPage } from "./pages/CatalogPage";
import { AgentLogsPage } from "./pages/AgentLogsPage";
import { ArtifactsPage } from "./pages/ArtifactsPage";
import { SafetyPage } from "./pages/SafetyPage";
import { TradingSummaryPage } from "./pages/TradingSummaryPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 5_000,
    },
  },
});

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<OverviewPage />} />
            <Route path="strategy" element={<StrategyPage />} />
            <Route path="trading" element={<TradingSummaryPage />} />
            <Route path="evidence" element={<EvidencePage />} />
            <Route path="catalog" element={<CatalogPage />} />
            <Route path="agent-logs" element={<AgentLogsPage />} />
            <Route path="artifacts" element={<ArtifactsPage />} />
            <Route path="safety" element={<SafetyPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
