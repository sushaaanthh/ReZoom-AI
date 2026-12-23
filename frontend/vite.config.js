import { defineConfig } from 'vite';

export default defineConfig({
  root: '.',
  publicDir: false,
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:5000',
      '/parse': 'http://127.0.0.1:5000',
      '/optimize': 'http://127.0.0.1:5000',
      '/analyze': 'http://127.0.0.1:5000',
      '/generate': 'http://127.0.0.1:5000',
      '/health': 'http://127.0.0.1:5000',
    },
  },
  build: {
    outDir: 'dist',
    rollupOptions: {
      input: {
        main: './index.html',
        dashboard: './dashboard.html',
      },
    },
  },
});
