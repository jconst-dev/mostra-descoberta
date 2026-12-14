import { describe, expect, it, vi, afterEach } from 'vitest'
import { api, ApiError, takeFragment } from '../../src/api'
import { standFromText } from '../../src/visitor/Scanner'

describe('standFromText', () => {
  it('reads the token from a poster URL fragment', () => {
    expect(standFromText('https://mostra.example/avaliar#t=ab12cd34')).toBe('AB12CD34')
  })
  it('accepts a typed token and legacy 5-character tokens', () => {
    expect(standFromText(' x9y8z ')).toBe('X9Y8Z')
  })
  it('rejects unrelated QR content', () => {
    expect(standFromText('https://example.com/?q=1')).toBeNull()
    expect(standFromText('MD-ABCDEFGH')).toBeNull()
  })
})

describe('takeFragment', () => {
  it('returns the credential and removes it from the address bar', () => {
    history.replaceState(null, '', '/avaliar#t=ABC123')
    expect(takeFragment('t')).toBe('ABC123')
    expect(window.location.hash).toBe('')
    expect(window.location.pathname).toBe('/avaliar')
  })
  it('returns null when absent', () => {
    history.replaceState(null, '', '/')
    expect(takeFragment('p')).toBeNull()
  })
})

describe('api client', () => {
  afterEach(() => { vi.unstubAllGlobals(); document.cookie = 'md_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT' })

  it('sends the CSRF header on unsafe methods', async () => {
    document.cookie = 'md_csrf=tok123'
    const fetch = vi.fn().mockResolvedValue(new Response('{"ok":true}', { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetch)
    await api('/x', { method: 'POST', json: { a: 1 } })
    const [url, init] = fetch.mock.calls[0]
    expect(url).toBe('/api/v1/x')
    expect(new Headers(init.headers).get('X-CSRF-Token')).toBe('tok123')
  })

  it('maps the error envelope to ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: 'paused', message: 'Pausado', request_id: 'r' } }), { status: 423, headers: { 'Content-Type': 'application/json' } })))
    await expect(api('/x')).rejects.toMatchObject({ status: 423, code: 'paused', message: 'Pausado' })
    await expect(api('/x')).rejects.toBeInstanceOf(ApiError)
  })
})
