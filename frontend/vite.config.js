import { defineConfig } from 'vite'
import { basename } from 'node:path'
import { argv, env } from 'node:process'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  // Node runs test files concurrently. Their middleware servers must not
  // replace the dev server's dependency cache or each other's on Windows.
  cacheDir: env.NODE_TEST_CONTEXT ? 'node_modules/.vite-tests/' + basename(argv[1]) : undefined,
  plugins: [react(), tailwindcss()],
  // Match the local API hostname so the browser can send same-site cookies.
  server: { host: '127.0.0.1' },
})
