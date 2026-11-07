import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The dev server forwards /api/* to the FastAPI backend, so the browser only
// ever talks to one origin and CORS never comes into play during development.
export default defineConfig({
  plugins: [react()],
  build: {
    // plotly is one large prebuilt bundle; splitting it gains nothing here
    chunkSizeWarningLimit: 6000,
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
