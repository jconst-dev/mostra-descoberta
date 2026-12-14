/** Team area: a team code (fragment #t=EQ-…) opens only that project's own results. */
import { useEffect, useState } from 'react'
import { ApiError, get, post, takeFragment } from '../api'
import type { Results } from '../types'
import { Button, Card, Empty, Loading, Message, Page, Table, TextInput } from '../ui'

function Login({ onOk, initialError }: { onOk: (r: Results) => void; initialError: string | null }) {
  const [token, setToken] = useState('')
  const [error, setError] = useState(initialError)
  const [busy, setBusy] = useState(false)
  return (
    <Card title="Acesso da equipe">
      <form className="flex flex-col gap-3" onSubmit={e => {
        e.preventDefault(); setBusy(true); setError(null)
        post<Results>('/team/session', { token }).then(onOk).catch((x: ApiError) => setError(x.message)).finally(() => setBusy(false))
      }}>
        <TextInput label="Código da equipe" placeholder="EQ-XXXXXXXXXXXX" value={token} onChange={e => setToken(e.target.value)} autoComplete="off" required maxLength={20} />
        <Message tone="error">{error}</Message>
        <Button type="submit" busy={busy}>Ver resultados</Button>
      </form>
    </Card>
  )
}

export function ResultsView({ r }: { r: Results }) {
  return (
    <>
      <Card title={`${r.code} · ${r.title}`}>
        <p className="text-slate-700">{r.team_name}</p>
        <dl className="mt-3 grid grid-cols-3 gap-2 text-center">
          <div><dt className="text-sm text-slate-600">Avaliações</dt><dd className="text-2xl font-bold">{r.evaluations}</dd></div>
          <div><dt className="text-sm text-slate-600">Pontos</dt><dd className="text-2xl font-bold">{r.total_points}</dd></div>
          <div><dt className="text-sm text-slate-600">Média</dt><dd className="text-2xl font-bold">{r.mean?.toFixed(2) ?? '—'}</dd></div>
        </dl>
        {r.alerts.map(a => <Message key={a} tone="warn">{a}</Message>)}
      </Card>
      {r.schemes.map(s => (
        <Card key={s.scheme_id} title={`Critérios (versão ${s.version}) · ${s.evaluations} avaliação(ões)`}>
          <Table head={['Critério', 'Média', 'Notas 1–5']} caption="Média por critério">
            {s.criteria.map(c => (
              <tr key={c.criterion_id}><td className="px-2 py-2">{c.label}</td><td className="px-2 py-2">{c.mean?.toFixed(2) ?? '—'}</td>
                <td className="px-2 py-2 font-mono">{Object.entries(c.distribution).map(([k, v]) => `${k}:${v}`).join('  ')}</td></tr>
            ))}
          </Table>
        </Card>
      ))}
      {!r.evaluations && <Empty>Ainda não há avaliações para este projeto.</Empty>}
    </>
  )
}

export function TeamPage() {
  const [r, setR] = useState<Results | null>(null)
  const [state, setState] = useState<'loading' | 'anon' | 'ready'>('loading')
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    const token = takeFragment('t')
    const p = token ? post<Results>('/team/session', { token }) : get<Results>('/team/results')
    p.then(x => { setR(x); setState('ready') }).catch((e: ApiError) => { if (token) setErr(e.message); setState('anon') })
  }, [])
  return (
    <Page header={<header className="bg-brand-800 px-4 py-3 text-white"><h1 className="mx-auto max-w-5xl text-lg font-semibold">Resultados da equipe</h1></header>}>
      {state === 'loading' && <Loading />}
      {state === 'anon' && <Login initialError={err} onOk={x => { setR(x); setState('ready') }} />}
      {state === 'ready' && r && (
        <>
          <div className="flex gap-2"><a className="text-brand-700 underline" href="/api/v1/team/export.csv">Baixar avaliações (CSV)</a>
            <Button variant="ghost" onClick={() => get<Results>('/team/results').then(setR)}>Atualizar</Button></div>
          <ResultsView r={r} />
        </>
      )}
    </Page>
  )
}
