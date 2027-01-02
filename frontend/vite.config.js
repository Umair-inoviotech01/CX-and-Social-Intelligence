import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const backend = process.env.BACKEND_URL || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/health': backend,
      '/api': backend,
      '/sources': backend,
      '/mentions': backend,
      '/media': backend,
      '/sync': backend,
      '/gbp': backend,
      '/locations': backend,
      '/listings': backend,
      '/listing-changes': backend,
      '/reviews': backend,
      '/metrics': backend,
      '/rank-keywords': backend,
      '/ranks': backend,
      '/reports': backend,
      '/reports.csv': backend,
      '/oauth': backend,
      '/listening-queries': backend,
      '/sentiment': backend,
      '/alerts': backend,
      '/alert-rules': backend,
      '/tags': backend,
      '/tag-rules': backend,
      '/mention-tags': backend,
      '/themes': backend,
      '/cohorts': backend,
    },
  },
})
