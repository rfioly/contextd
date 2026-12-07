import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': new URL('./src', import.meta.url).pathname,
    },
  },
  server: {
    host: '0.0.0.0',
    port: 5174,
    proxy: {
      '/v1': { target: 'http://127.0.0.1:8010', changeOrigin: true },
      '/healthz': { target: 'http://127.0.0.1:8010', changeOrigin: true },
      '/readyz': { target: 'http://127.0.0.1:8010', changeOrigin: true },
      '/metrics': { target: 'http://127.0.0.1:8010', changeOrigin: true },
    },
  },
})
