import { BrowserRouter } from "react-router";

import { ApiProvider } from "./api/ApiContext";
import type { AthenaApi } from "./api/client";
import { AuthProvider } from "./auth/AuthContext";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { AppRoutes } from "./routes";

export default function App({ api }: { api: AthenaApi }) {
  return (
    <ErrorBoundary>
      <ApiProvider api={api}>
        <BrowserRouter>
          <AuthProvider>
            <AppRoutes />
          </AuthProvider>
        </BrowserRouter>
      </ApiProvider>
    </ErrorBoundary>
  );
}
