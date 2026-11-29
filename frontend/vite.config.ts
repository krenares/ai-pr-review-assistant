import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Same-origin API in development: cookies stay first-party and no credentials reach the client.
// API_PROXY_TARGET (server-side, never exposed to the browser) can point at another local backend.
const environment = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env ?? {}
const backend = { target: environment.API_PROXY_TARGET || 'http://127.0.0.1:8000', changeOrigin: false }

export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': backend, '/health': backend } },
})
