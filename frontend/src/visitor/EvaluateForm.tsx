import { useEffect, useState } from 'react'
import { ApiError, get, post } from '../api'
import type { Badge, Progress, Stand } from '../types'
import { Button, Card, Loading, Message } from '../ui'

type Result = { points: number; replayed: boolean; new_badges: Badge[]; passport: Progress }
const draftKey = (t: string) => `md-draft-${t}`  // scores only: never credentials

export function EvaluateForm({ token, onDone, onBack }: { token: string; onDone: (p: Progress, b: Badge[]) => void; onBack: () => void }) {
  const [stand, setStand] = useState<Stand | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [scores, setScores] = useState<(number | null)[]>([])
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    get<Stand>(`/visitor/stands/${encodeURIComponent(token)}`)
      .then(s => {
        setStand(s)
        const saved = JSON.parse(sessionStorage.getItem(draftKey(token)) ?? 'null')
        setScores(Array.isArray(saved) && saved.length === s.scheme.criteria.length ? saved : s.scheme.criteria.map(() => null))
      })
      .catch((e: ApiError) => setError(e.message))
  }, [token])

  if (error) return <Card><Message tone="error">{error}</Message><div className="mt-3"><Button variant="secondary" onClick={onBack}>Voltar</Button></div></Card>
  if (!stand) return <Loading />
  const scale = Array.from({ length: stand.scheme.scale_max - stand.scheme.scale_min + 1 }, (_, i) => stand.scheme.scale_min + i)
  const complete = scores.every(s => s !== null)

  const submit = async () => {
    setBusy(true); setError(null)
    try {
      const r = await post<Result>('/visitor/evaluations', { stand_token: token, scores })
      sessionStorage.removeItem(draftKey(token))
      onDone(r.passport, r.new_badges)
    } catch (e) {
      // The server is the authority: nothing is considered sent until it confirms.
      setError(e instanceof ApiError ? e.message : 'Não foi possível enviar.')
    } finally { setBusy(false) }
  }

  return (
    <Card title={<><span className="block text-sm font-normal text-slate-600">{stand.code} · {stand.team_name}</span>{stand.title}</>}>
      {stand.summary && <p className="mb-3 text-slate-700">{stand.summary}</p>}
      {stand.already_evaluated ? <Message tone="info">Você já avaliou este projeto. A média e o progresso não mudam.</Message> : (
        <form onSubmit={e => { e.preventDefault(); void submit() }} className="flex flex-col gap-4">
          <p className="text-sm text-slate-600">Dê uma nota de {scale[0]} (pouco) a {scale[scale.length - 1]} (muito) para cada critério. Todas são obrigatórias.</p>
          {stand.scheme.criteria.map((c, i) => (
            <fieldset key={c.id} className="rounded-lg ring-1 ring-slate-200 p-3">
              <legend className="px-1 font-medium">{c.label}</legend>
              <div className="mt-2 flex gap-2">
                {scale.map(v => (
                  <label key={v} className={`flex min-h-11 min-w-11 flex-1 cursor-pointer items-center justify-center rounded-lg text-lg font-semibold ring-1 has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-accent-500 ${scores[i] === v ? 'bg-brand-700 text-white ring-brand-700' : 'bg-white ring-slate-300'}`}>
                    <input type="radio" className="sr-only" name={`c${c.id}`} value={v} checked={scores[i] === v}
                      onChange={() => { const n = [...scores]; n[i] = v; setScores(n); sessionStorage.setItem(draftKey(token), JSON.stringify(n)) }} />
                    {v}
                  </label>
                ))}
              </div>
            </fieldset>
          ))}
          <Message tone="error">{error}</Message>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" busy={busy} disabled={!complete}>Enviar avaliação</Button>
            <Button type="button" variant="ghost" onClick={onBack}>Voltar</Button>
          </div>
          {!complete && <p className="text-sm text-slate-600" aria-live="polite">Faltam {scores.filter(s => s === null).length} critério(s).</p>}
        </form>
      )}
    </Card>
  )
}
