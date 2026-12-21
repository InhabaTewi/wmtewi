import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import { writeFileSync } from 'node:fs'
import { resolve } from 'node:path'

const coreApiTarget = process.env.VITE_API_PROXY_TARGET ?? 'http://localhost:8000'
const desktopAgentTarget = process.env.VITE_DESKTOP_AGENT_PROXY_TARGET ?? 'http://127.0.0.1:8765'
const appBase = process.env.VITE_APP_BASE ?? '/'
const apiBase = process.env.VITE_API_BASE_URL ?? appBase.replace(/\/$/, '')
const buildCommit = process.env.VITE_BUILD_COMMIT ?? 'unknown'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), {
    name: 'inaba-build-info',
    writeBundle(options) {
      writeFileSync(resolve(options.dir ?? 'dist', 'build-info.json'), `${JSON.stringify({ commit: buildCommit, app_base: appBase, api_base: apiBase }, null, 2)}\n`)
    },
  }],
  base: appBase,
  server: {
    proxy: {
      '^/tewi/(auth|me|user|admin)(/|$)': {
        target: coreApiTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/tewi/, ''),
      },
      '/auth': coreApiTarget,
      '/me': coreApiTarget,
      '/user': coreApiTarget,
      '/admin': coreApiTarget,
      '/desktop-agent': {
        target: desktopAgentTarget,
        changeOrigin: false,
      },
    },
  },
  test: {
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
