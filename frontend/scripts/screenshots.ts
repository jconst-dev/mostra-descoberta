// Generates docs/screenshots from a running demo (seed-demo completo). Not part of the test suite.
import { chromium, devices } from '@playwright/test'

const BASE = process.env.SHOT_BASE ?? 'http://localhost:8000'
const OUT = '../docs/screenshots'  // run from frontend/: node --experimental-strip-types scripts/screenshots.ts
const { PASSPORT, STAND, ADMIN_EMAIL, ADMIN_PASSWORD, EVENT_ID } = process.env as Record<string, string>

const browser = await chromium.launch()
const phone = await browser.newContext({ ...devices['Pixel 7'], baseURL: BASE, locale: 'pt-BR' })
const p = await phone.newPage()
await p.goto(`/#p=${PASSPORT}`)
await p.getByText('Seu progresso').waitFor()
await p.screenshot({ path: `${OUT}/visitor-progress.png`, fullPage: true })
await p.goto(`/avaliar#t=${STAND}`)
await p.getByRole('button', { name: 'Voltar' }).first().waitFor()
await p.screenshot({ path: `${OUT}/visitor-stand.png` })

const desk = await browser.newContext({ viewport: { width: 1366, height: 900 }, baseURL: BASE, locale: 'pt-BR' })
await desk.addInitScript(id => localStorage.setItem('md-admin-event', id), EVENT_ID)
const a = await desk.newPage()
await a.goto('/admin')
await a.getByLabel('E-mail').fill(ADMIN_EMAIL)
await a.getByLabel('Senha').fill(ADMIN_PASSWORD)
await a.getByRole('button', { name: 'Entrar' }).click()
await a.getByText('Passaportes emitidos').waitFor()
await a.waitForTimeout(500)
await a.screenshot({ path: `${OUT}/admin-indicators.png`, fullPage: true })
await a.getByRole('button', { name: 'Ranking', exact: true }).click()
await a.getByRole('table', { name: 'Ranking' }).waitFor()
await a.screenshot({ path: `${OUT}/admin-ranking.png` })
await a.getByRole('button', { name: 'Passaportes', exact: true }).click()
await a.getByRole('button', { name: 'Próximo passaporte' }).click()
await a.getByRole('button', { name: 'Confirmar entrega' }).waitFor()
await a.screenshot({ path: `${OUT}/admin-delivery.png` })
await browser.close()
