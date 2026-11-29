import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // The browser calls the app's own origin (/api/v1) and Vite
    // forwards it to Django on :8000 — so the app works wherever
    // the frontend is served from (your laptop, or a codespace)
    // with no CORS setup and no API URL to guess. The frontend
    // still defaults to http://localhost:8000 when VITE_API_URL is
    // unset; set VITE_API_URL=/api/v1 to use this proxy.
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
