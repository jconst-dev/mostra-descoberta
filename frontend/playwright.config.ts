import { defineConfig, devices } from '@playwright/test'

// Runs against a live backend serving the built SPA (see docs/development.md, "E2E").
export default defineConfig({
  testDir: './tests/e2e',
  timeout: 60_000,
  retries: 0,
  reporter: [['list']],
  use: { baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:8000', trace: 'retain-on-failure' },
  projects: [
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
    { name: 'tablet', use: { ...devices['Galaxy Tab S9'] } },
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
  ],
})
