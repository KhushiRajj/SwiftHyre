import { defineConfig } from 'vitest/config';
import { loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'SWIFTHYRE_');
  return {
    plugins: [react()],
    server: {
      proxy: {
        '/api': env.SWIFTHYRE_API_PROXY || 'http://127.0.0.1:5000',
      },
    },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: './src/test-setup.ts'
    }
  };
});
