import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Match the local API hostname so the browser can send same-site cookies.
  server: { host: '127.0.0.1' },
})
