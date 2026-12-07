import { Outlet } from "react-router";

import { LeftNav } from "./LeftNav";
import { TopNav } from "./TopNav";

export function AppShell() {
  return (
    <div className="shell">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <TopNav />
      <div className="shell__body">
        <LeftNav />
        <main id="main" className="shell__main" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
