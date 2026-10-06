import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const coreApiTarget = process.env.VITE_API_PROXY_TARGET ?? 'http://localhost:8000'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  base: process.env.VITE_APP_BASE ?? '/',
  server: {
    proxy: {
      '/auth': coreApiTarget,
      '/me': coreApiTarget,
      '/user': coreApiTarget,
      '/admin': coreApiTarget,
    },
  },
  test: {
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
