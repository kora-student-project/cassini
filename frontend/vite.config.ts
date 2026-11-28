import { defineConfig } from 'vite';

// No React plugin: esbuild compiles TSX with the automatic JSX runtime.
export default defineConfig({
  esbuild: { jsx: 'automatic' },
  // In development the UI runs on :5173 and forwards API calls to the backend on :8000.
  server: { host: true, proxy: { '/api': 'http://localhost:8000' } },
});
