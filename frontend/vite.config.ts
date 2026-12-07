import { fileURLToPath } from 'node:url'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  // The Google Maps browser key lives in the repo-root `.env` as
  // `PUBLIC_GOOGLE_MAPS_API_KEY` (a public key, safe to ship to the client).
  // Vite only reads env from this directory, so load the repo root explicitly
  // and expose just that one value to the client.
  const rootDir = fileURLToPath(new URL('..', import.meta.url))
  const rootEnv = loadEnv(mode, rootDir, '')
  const googleMapsKey =
    process.env.PUBLIC_GOOGLE_MAPS_API_KEY ??
    rootEnv.PUBLIC_GOOGLE_MAPS_API_KEY ??
    ''

  return {
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    define: {
      'import.meta.env.PUBLIC_GOOGLE_MAPS_API_KEY':
        JSON.stringify(googleMapsKey),
    },
  }
})
