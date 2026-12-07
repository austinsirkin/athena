/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "mock" runs the UI against the in-memory API; anything else uses the real API. */
  readonly VITE_ATHENA_API?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
