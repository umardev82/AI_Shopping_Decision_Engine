import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const api = { '/api': { target: process.env.API_URL ?? 'http://127.0.0.1:8000' } }

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: api },
  preview: { port: 4173, proxy: api },
  test: { environment: 'jsdom', globals: true },
})
