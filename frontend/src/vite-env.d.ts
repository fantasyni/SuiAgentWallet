/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_URL: string;
  readonly VITE_WS_URL: string;
  readonly VITE_API_BASE_URL?: string;
  /** Public GitHub (or doc site) URL for in-app "full documentation" link; optional. */
  readonly VITE_SUIAGENT_REPO_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
