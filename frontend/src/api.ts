/** API client: same-origin cookies, CSRF double-submit header, stable error envelope. */

export class ApiError extends Error {
  status: number
  code: string
  details?: unknown
  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

function cookie(name: string): string | null {
  const m = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'))
  return m ? decodeURIComponent(m[1]) : null
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const method = (init.method ?? 'GET').toUpperCase()
  if (init.json !== undefined) headers.set('Content-Type', 'application/json')
  if (method !== 'GET') {
    const csrf = cookie('md_csrf')
    if (csrf) headers.set('X-CSRF-Token', csrf)
  }
  let res: Response
  try {
    res = await fetch('/api/v1' + path, {
      ...init,
      method,
      headers,
      credentials: 'same-origin',
      body: init.json !== undefined ? JSON.stringify(init.json) : init.body,
    })
  } catch {
    throw new ApiError(0, 'network', 'Sem conexão com o servidor. Verifique a internet e tente novamente.')
  }
  if (res.status === 204) return undefined as T
  const body = await res.json().catch(() => null)
  if (!res.ok) {
    const e = body?.error
    throw new ApiError(res.status, e?.code ?? 'http_error', e?.message ?? 'Erro inesperado.', e?.details)
  }
  return body as T
}

export const get = <T,>(p: string) => api<T>(p)
export const post = <T,>(p: string, json?: unknown) => api<T>(p, { method: 'POST', json: json ?? {} })
export const patch = <T,>(p: string, json: unknown) => api<T>(p, { method: 'PATCH', json })
export const put = <T,>(p: string, json: unknown) => api<T>(p, { method: 'PUT', json })
export const del = <T,>(p: string) => api<T>(p, { method: 'DELETE' })

/** Reads a credential from the URL fragment (#p=..., #t=...) and removes it from the address bar. */
export function takeFragment(key: string): string | null {
  const params = new URLSearchParams(window.location.hash.slice(1))
  const v = params.get(key)
  if (v) history.replaceState(null, '', window.location.pathname + window.location.search)
  return v
}

export function fmtTime(iso: string | null | undefined, tz?: string): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('pt-BR', { timeZone: tz, dateStyle: 'short', timeStyle: 'short' })
}
