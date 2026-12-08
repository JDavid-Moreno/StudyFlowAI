import { defineConfig } from '@playwright/test';

// Prueba de humo del front con el cliente simulado (sin levantar la API).
// Uso: npm run test:e2e (la primera vez, npx playwright install chromium).
export default defineConfig({
  testDir: 'e2e',
  timeout: 60_000,
  use: {
    baseURL: 'http://localhost:5174',
    viewport: { width: 1280, height: 900 },
    // PW_CHROMIUM permite usar un Chromium ya instalado en vez del que descarga Playwright
    launchOptions: process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {},
  },
  webServer: {
    command: 'npx vite --port 5174 --strictPort',
    url: 'http://localhost:5174',
    env: { VITE_API_MODO: 'simulada' },
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
