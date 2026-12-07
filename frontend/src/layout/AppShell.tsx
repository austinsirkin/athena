import { useEffect } from "react";
import { Outlet, useLocation } from "react-router";

import { LeftNav } from "./LeftNav";
import { TopNav } from "./TopNav";

/** New page, new scroll position: start at the top, as a full page load would. */
function useScrollToTopOnNavigate() {
  const { pathname } = useLocation();
  useEffect(() => {
    if (typeof window.scrollTo === "function") window.scrollTo(0, 0);
  }, [pathname]);
}

export function AppShell() {
  useScrollToTopOnNavigate();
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
