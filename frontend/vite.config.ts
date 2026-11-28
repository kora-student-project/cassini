import { defineConfig } from 'vite';

// No React plugin: esbuild compiles TSX with the automatic JSX runtime.
export default defineConfig({
  esbuild: { jsx: 'automatic' },
});
