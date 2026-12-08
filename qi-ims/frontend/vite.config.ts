import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev: `npm run dev` serves on :5173 and forwards /api to the FastAPI backend.
// Build: `npm run build` writes frontend/dist, which FastAPI serves on :8800.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: 'http://127.0.0.1:8800', changeOrigin: false },
    },
  },
  build: { outDir: 'dist', emptyOutDir: true },
})
