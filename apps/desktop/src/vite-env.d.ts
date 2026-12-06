/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string;
  readonly VITE_VETMED_ENABLE_SYNC_UI?: string;
}
interface ImportMeta {
  readonly env: ImportMetaEnv;
}
