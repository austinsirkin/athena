import { Link } from "react-router";

import { useApi } from "../api/ApiContext";
import { useCurrentUser } from "../auth/AuthContext";
import { canCreateCases } from "../auth/roles";
import { EmptyState, ErrorState, Spinner } from "../components/Feedback";
import { useAsync } from "../lib/hooks";
import { CaseTable } from "./CaseTable";

export function DashboardPage() {
  const api = useApi();
  const user = useCurrentUser();
  const { state, reload } = useAsync(() => api.recentCases(), [api]);
  const firstName = user.name.split(/\s+/)[0] || user.name;

  return (
    <section className="page">
      <header className="page__header">
        <div>
          <p className="eyebrow">Dashboard</p>
          <h1>Welcome back, {firstName}</h1>
        </div>
        {canCreateCases(user.role) && (
          <Link to="/cases/new" className="btn btn--primary">
            Create case
          </Link>
        )}
      </header>
      <div className="card">
        <h2>Your 10 most recent cases</h2>
        {state.status === "loading" && <Spinner label="Loading your cases" />}
        {state.status === "error" && <ErrorState error={state.error} message={state.message} onRetry={reload} />}
        {state.status === "success" &&
          (state.data.length ? (
            <CaseTable cases={state.data.slice(0, 10)} caption="Your most recent cases" />
          ) : (
            <EmptyState title="No cases yet">
              <p>Cases you create or are assigned to appear here. Use the search on the left to find any case.</p>
            </EmptyState>
          ))}
      </div>
    </section>
  );
}
