import { describe, expect, it, vi, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { EvaluateForm } from '../../src/visitor/EvaluateForm'

const stand = {
  project_id: 1, code: 'P01', title: 'Robô', team_name: 'T', summary: '', location: 'Sala 1', course: null, already_evaluated: false,
  scheme: { id: 1, version: 1, scale_min: 1, scale_max: 5, criteria: [{ id: 1, label: 'Criatividade', weight: '1' }, { id: 2, label: 'Clareza', weight: '1' }] },
}
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'Content-Type': 'application/json' } })

describe('EvaluateForm', () => {
  afterEach(() => { vi.unstubAllGlobals(); sessionStorage.clear() })

  it('only enables sending after every criterion is scored and reports server errors', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(json(stand))
      .mockResolvedValueOnce(json({ error: { code: 'paused', message: 'Avaliações pausadas', request_id: 'x' } }, 423))
    vi.stubGlobal('fetch', fetch)
    const onDone = vi.fn()
    render(<EvaluateForm token="ABC123" onDone={onDone} onBack={() => undefined} />)
    const send = await screen.findByRole('button', { name: /enviar/i })
    expect(send).toBeDisabled()
    const groups = screen.getAllByRole('group')
    await userEvent.click(groups[0].querySelectorAll('input')[4])
    expect(send).toBeDisabled()
    await userEvent.click(groups[1].querySelectorAll('input')[2])
    expect(send).toBeEnabled()
    await userEvent.click(send)
    expect(await screen.findByText('Avaliações pausadas')).toBeInTheDocument()
    expect(onDone).not.toHaveBeenCalled()
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ stand_token: 'ABC123', scores: [5, 3] })
  })
})
