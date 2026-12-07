import { useEffect, useState } from "react";

import { fetchMeta, type Meta } from "./api/meta";

/** Placeholder shell. The real UI (dashboard, navs, pages) lands in stage 4. */
export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchMeta().then((result) => {
      if (!active) return;
      if (result.ok) setMeta(result.value);
      else setError(result.error);
    });
    return () => {
      active = false;
    };
  }, []);

  return (
    <main>
      <h1>Athena</h1>
      {meta && <p>API version {meta.version}</p>}
      {error && <p role="alert">API unavailable ({error})</p>}
      {!meta && !error && <p>Connecting…</p>}
    </main>
  );
}
