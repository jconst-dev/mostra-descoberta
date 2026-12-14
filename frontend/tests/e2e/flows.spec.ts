import { expect, test, type APIRequestContext } from '@playwright/test'

declare const process: { env: Record<string, string | undefined> } // Node global in the Playwright runner

const ADMIN = { email: process.env.E2E_ADMIN_EMAIL ?? 'e2e-admin@example.org', password: process.env.E2E_ADMIN_PASSWORD ?? 'e2e-password-123' }

/** Authenticated API helper: CSRF double-submit header taken from the cookie. */
async function staff(request: APIRequestContext) {
  expect((await request.post('/api/v1/auth/login', { data: ADMIN })).ok()).toBeTruthy()
  const csrf = (await request.storageState()).cookies.find(c => c.name === 'md_csrf')!.value
  return async <T>(method: 'POST' | 'PATCH', path: string, data: unknown = {}): Promise<T> => {
    const r = await request.fetch(`/api/v1${path}`, { method, data, headers: { 'X-CSRF-Token': csrf } })
    expect(r.ok(), `${method} ${path}: ${await r.text()}`).toBeTruthy()
    return r.json() as Promise<T>
  }
}

type Call = Awaited<ReturnType<typeof staff>>
type Setup = { eventId: number; passport: string; stand: string; team: string; call: Call }

async function setup(request: APIRequestContext, slug: string): Promise<Setup> {
  const call = await staff(request)
  const ev = await call<{ id: number }>('POST', '/events', { slug, name: `Mostra E2E ${slug}`, challenge_goal: 1 })
  const base = `/events/${ev.id}`
  const course = await call<{ id: number }>('POST', `${base}/courses`, { name: 'Informática' })
  const proj = await call<{ id: number; stand_token: string }>('POST', `${base}/projects`, {
    code: 'P01', title: 'Robô seguidor de linha', team_name: 'Equipe Alfa', location: 'Bloco A', course_id: course.id,
    criteria: [{ label: 'Criatividade' }, { label: 'Clareza' }],
  })
  const team = await call<{ team_token: string }>('POST', `${base}/projects/${proj.id}/team-token`)
  await call('POST', `${base}/passports`, { quantity: 3 })
  const next = await call<{ id: number; code: string }>('POST', `${base}/passports/next`)
  await call('POST', `${base}/passports/${next.id}/delivery`, { school_id: null, class_id: null })
  await call('POST', `${base}/status`, { status: 'open' })
  return { eventId: ev.id, passport: next.code, stand: proj.stand_token, team: team.team_token, call }
}

test('visitor activates, evaluates a stand, earns the challenge; team sees the result', async ({ page, request, browser }, info) => {
  const s = await setup(request, `e2e-${info.project.name}-${Date.now()}`)

  await page.goto(`/#p=${s.passport}`)
  await expect(page.getByText('Seu progresso')).toBeVisible()
  await expect(page).toHaveURL(/\/$/) // credential removed from the address bar
  await expect(page.getByLabel('Código do seu passaporte')).toHaveText(s.passport)

  await page.goto(`/avaliar#t=${s.stand}`)
  await expect(page.getByText('Robô seguidor de linha')).toBeVisible()
  const send = page.getByRole('button', { name: /enviar/i })
  await expect(send).toBeDisabled()
  for (const group of await page.getByRole('group').all()) await group.locator('label').last().click()
  await send.click()
  await expect(page.getByText(/Avaliação registrada/)).toBeVisible()
  await expect(page.getByText('Desafio concluído', { exact: false })).toBeVisible()

  // Same stand again: the server refuses a second evaluation from the same passport.
  await page.goto(`/avaliar#t=${s.stand}`)
  await expect(page.getByText(/já avaliou/i)).toBeVisible()

  const team = await browser.newPage()
  await team.goto(`/equipe#t=${s.team}`)
  await expect(team.getByText('Avaliações', { exact: true })).toBeVisible()
  await expect(team.getByRole('definition').first()).toHaveText('1')
  await team.close()
})

test('organizer logs in and sees indicators; wrong password is refused', async ({ page, request }, info) => {
  await setup(request, `e2e-adm-${info.project.name}-${Date.now()}`)
  await page.goto('/admin')
  await page.getByLabel('E-mail').fill(ADMIN.email)
  await page.getByLabel('Senha').fill('wrong-password-000')
  await page.getByRole('button', { name: 'Entrar' }).click()
  await expect(page.getByRole('alert').or(page.getByText(/inválid|incorret/i)).first()).toBeVisible()
  await page.getByLabel('Senha').fill(ADMIN.password)
  await page.getByRole('button', { name: 'Entrar' }).click()
  await expect(page.getByText('Indicadores')).toBeVisible()
  await expect(page.getByText('Passaportes emitidos')).toBeVisible()
  await page.getByRole('button', { name: 'Ranking', exact: true }).click()
  await expect(page.getByRole('table', { name: 'Ranking' })).toBeVisible()
})

test('invalid passport code shows a clear message', async ({ page }) => {
  await page.goto('/#p=MD-ZZZZZZZZ')
  await expect(page.getByText(/não encontrado/i)).toBeVisible()
  await expect(page.getByLabel('Código do passaporte')).toBeVisible()
})

test('pages load without console errors and work with the keyboard only', async ({ page, request }, info) => {
  const s = await setup(request, `e2e-kbd-${info.project.name}-${Date.now()}`)
  const errors: string[] = []
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()) })
  page.on('pageerror', e => errors.push(e.message))

  await page.goto('/')
  await page.getByLabel('Código do passaporte').waitFor()
  await page.keyboard.press('Tab') // skip link
  await expect(page.getByRole('link', { name: 'Pular para o conteúdo' })).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(page.getByLabel('Código do passaporte')).toBeFocused()
  await page.keyboard.type(s.passport)
  await page.keyboard.press('Enter')
  await expect(page.getByText('Seu progresso')).toBeVisible()

  await page.goto('/equipe')
  await expect(page.getByLabel('Código da equipe')).toBeVisible()
  await page.goto('/admin')
  await page.getByLabel('E-mail').focus()
  await page.keyboard.type(ADMIN.email)
  await page.keyboard.press('Tab')
  await page.keyboard.type(ADMIN.password)
  await page.keyboard.press('Enter')
  await expect(page.getByText('Indicadores')).toBeVisible()
  // Expected, not script errors: 401 from /auth/me before signing in, and the browser ignoring COOP when
  // the suite reaches the server over plain HTTP on a non-localhost name (production is HTTPS).
  expect(errors.filter(e => !/401|Unauthorized|Cross-Origin-Opener-Policy header has been ignored/.test(e))).toEqual([])
})

test('notice and raffle reach the visitor', async ({ page, request }, info) => {
  const s = await setup(request, `e2e-raf-${info.project.name}-${Date.now()}`)
  await page.goto(`/#p=${s.passport}`)
  await expect(page.getByText('Seu progresso')).toBeVisible()
  await page.goto(`/avaliar#t=${s.stand}`)
  await expect(page.getByText('Robô seguidor de linha')).toBeVisible()
  for (const group of await page.getByRole('group').all()) await group.locator('label').nth(3).click()
  await page.getByRole('button', { name: /enviar/i }).click()
  await expect(page.getByText(/Avaliação registrada/)).toBeVisible()

  const { call } = s // the setup session: a second login on this context would need its CSRF token
  await call('POST', `/events/${s.eventId}/notifications`, { audience: 'visitors', title: 'Palestra às 15h', body: 'Auditório principal.' })
  const draw = await call<{ winner_code: string }>('POST', `/events/${s.eventId}/raffles`, { prize: 'Kit de robótica' })
  expect(draw.winner_code).toBe(s.passport) // the only eligible passport
  await page.reload()
  await expect(page.getByText('Palestra às 15h')).toBeVisible()
  await expect(page.getByText(/Você ganhou: Kit de robótica/)).toBeVisible()
})
