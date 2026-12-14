/** Visitor area (mobile-first): activation, progress, badges, scanner, evaluation, map, notices. */
import { useCallback, useEffect, useState } from 'react'
import { ApiError, get, post, takeFragment } from '../api'
import { useEventStream, useOnline } from '../hooks'
import type { Badge, Notice, Progress, PublicProject } from '../types'
import { Button, Card, Empty, Loading, Message, Page, Tag, TextInput } from '../ui'
import { EvaluateForm } from './EvaluateForm'
import { Scanner } from './Scanner'

type View = { name: 'home' } | { name: 'scan' } | { name: 'evaluate'; token: string } | { name: 'map' }

function Header({ p }: { p: Progress | null }) {
  return (
    <header className="bg-brand-800 text-white">
      <div className="mx-auto flex max-w-5xl items-center justify-between gap-2 px-3 py-3 sm:px-5">
        <div>
          <p className="text-xs uppercase tracking-wide text-brand-100">Passaporte da Descoberta</p>
          <h1 className="text-lg font-semibold">{p?.event_name ?? 'Mostra em Descoberta'}</h1>
        </div>
        {p && <span className="font-mono text-sm" aria-label="Código do seu passaporte">{p.code}</span>}
      </div>
    </header>
  )
}

function Activate({ onActive, initialError }: { onActive: (p: Progress) => void; initialError?: string | null }) {
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(initialError ?? null)
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    setBusy(true); setError(null)
    try { onActive(await post<Progress>('/visitor/session', { code })) } catch (e) { setError(e instanceof ApiError ? e.message : String(e)) } finally { setBusy(false) }
  }
  return (
    <Card title="Ative seu passaporte">
      <p className="mb-3 text-slate-700">Aponte a câmera do celular para o QR do seu cartão ou digite o código impresso nele. Não pedimos nome, telefone nem e-mail.</p>
      <form className="flex flex-col gap-3" onSubmit={e => { e.preventDefault(); void submit() }}>
        <TextInput label="Código do passaporte" placeholder="MD-XXXXXXXX" value={code} onChange={e => setCode(e.target.value)} autoCapitalize="characters" autoComplete="off" required maxLength={20} />
        <Message tone="error">{error}</Message>
        <Button type="submit" busy={busy}>Entrar</Button>
      </form>
    </Card>
  )
}

function ProgressCard({ p }: { p: Progress }) {
  const pct = Math.min(100, Math.round((p.signatures / p.goal) * 100))
  return (
    <Card title="Seu progresso">
      <p className="text-3xl font-bold text-brand-800">{p.signatures} <span className="text-base font-normal text-slate-600">assinatura(s)</span></p>
      <div className="mt-2 h-3 overflow-hidden rounded-full bg-slate-200" role="progressbar" aria-valuemin={0} aria-valuemax={p.goal} aria-valuenow={Math.min(p.signatures, p.goal)} aria-label="Desafio principal">
        <div className="h-full bg-accent-500" style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-2 text-slate-700">{p.completed ? '🏅 Desafio concluído! Você concorre aos sorteios.' : `Avalie ${p.goal - p.signatures} projeto(s) diferente(s) para concluir o desafio.`}</p>
      {p.school && <p className="mt-1 text-sm text-slate-600">{p.school}{p.school_class ? ` · ${p.school_class}` : ''}</p>}
    </Card>
  )
}

function Badges({ badges, fresh }: { badges: Badge[]; fresh: Set<string> }) {
  return (
    <Card title={`Selos (${badges.filter(b => b.earned).length}/${badges.length})`}>
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {badges.map(b => (
          <li key={b.key} className={`rounded-lg p-3 ring-1 ${b.earned ? 'bg-brand-50 ring-brand-100' : 'bg-slate-50 opacity-70 ring-slate-200'} ${fresh.has(b.key) ? 'ring-2 ring-accent-500' : ''}`}>
            <span className="text-2xl" aria-hidden>{b.earned ? b.icon : '🔒'}</span>
            <p className="font-medium">{b.name}{b.is_main && <span className="sr-only"> (desafio principal)</span>}</p>
            <p className="text-sm text-slate-600">{b.description}</p>
            <p className="sr-only">{b.earned ? 'Conquistado' : 'Ainda não conquistado'}</p>
          </li>
        ))}
      </ul>
    </Card>
  )
}

function ProjectMap({ onBack }: { onBack: () => void }) {
  const [list, setList] = useState<PublicProject[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [q, setQ] = useState('')
  useEffect(() => { get<PublicProject[]>('/visitor/projects').then(setList).catch((e: ApiError) => setError(e.message)) }, [])
  const shown = (list ?? []).filter(p => `${p.code} ${p.title} ${p.course ?? ''} ${p.location}`.toLowerCase().includes(q.toLowerCase()))
  return (
    <Card title="Onde estão os projetos?" actions={<Button variant="ghost" onClick={onBack}>Voltar</Button>}>
      <Message tone="error">{error}</Message>
      {!list && !error ? <Loading /> : (
        <>
          <TextInput label="Buscar por nome, curso ou local" value={q} onChange={e => setQ(e.target.value)} type="search" />
          <ul className="mt-3 divide-y divide-slate-100">
            {shown.map(p => (
              <li key={p.id} className="py-2">
                <p className="font-medium">{p.code} · {p.title} {p.evaluated && <Tag tone="ok">avaliado</Tag>}</p>
                <p className="text-sm text-slate-600">{p.location || 'Local a confirmar'}{p.course ? ` · ${p.course}` : ''}</p>
              </li>
            ))}
            {!shown.length && <li><Empty>Nenhum projeto encontrado.</Empty></li>}
          </ul>
        </>
      )}
    </Card>
  )
}

function Notices({ eventId, version }: { eventId: number; version: number }) {
  const [items, setItems] = useState<Notice[]>([])
  useEffect(() => { get<Notice[]>(`/events/${eventId}/notifications/inbox`).then(setItems).catch(() => undefined) }, [eventId, version])
  if (!items.length) return null
  return (
    <Card title="Avisos">
      <ul className="flex flex-col gap-2">
        {items.map(n => (
          <li key={n.id} className="rounded-lg bg-slate-50 p-3">
            <p className="font-medium">{n.title}</p>{n.body && <p className="text-slate-700">{n.body}</p>}
            {!n.read && <button className="mt-1 text-sm text-brand-700 underline" onClick={() => post(`/events/${eventId}/notifications/${n.id}/read`).then(() => setItems(items.map(i => i.id === n.id ? { ...i, read: true } : i)))}>Marcar como lido</button>}
          </li>
        ))}
      </ul>
    </Card>
  )
}

export function VisitorApp() {
  const [p, setP] = useState<Progress | null>(null)
  const [state, setState] = useState<'loading' | 'anon' | 'ready'>('loading')
  const [initialError, setInitialError] = useState<string | null>(null)
  const [view, setView] = useState<View>(() => {
    const t = window.location.pathname.startsWith('/avaliar') ? takeFragment('t') : null
    return t ? { name: 'evaluate', token: t.toUpperCase() } : { name: 'home' }
  })
  const [fresh, setFresh] = useState<Set<string>>(new Set())
  const [flash, setFlash] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const online = useOnline()

  const refresh = useCallback(() => get<Progress>('/visitor/me').then(x => { setP(x); setState('ready') }), [])
  useEffect(() => {
    const code = takeFragment('p')
    const start = code
      ? post<Progress>('/visitor/session', { code }).then(x => { setP(x); setState('ready') })
      : refresh()
    start.catch((e: ApiError) => { if (code) setInitialError(e.message); setState('anon') })
  }, [refresh])
  const stream = useEventStream(state === 'ready' && p ? p.event_id : null, () => { void refresh(); setVersion(v => v + 1) })

  const done = (np: Progress, badges: Badge[]) => {
    setP(np); setView({ name: 'home' }); setFresh(new Set(badges.map(b => b.key)))
    setFlash(`Avaliação registrada! +1 assinatura.${badges.length ? ` Novo selo: ${badges.map(b => b.name).join(', ')}.` : ''}`)
    if (window.location.pathname !== '/') history.replaceState(null, '', '/')
  }

  return (
    <Page header={<Header p={p} />}>
      {!online && <Message tone="warn">Você está sem internet. As avaliações só valem depois que o servidor confirma.</Message>}
      {state === 'ready' && stream === 'offline' && online && <Message tone="warn">Reconectando aos avisos em tempo real…</Message>}
      {state === 'loading' && <Loading />}
      {state === 'anon' && <Activate initialError={initialError} onActive={x => { setP(x); setState('ready') }} />}
      {state === 'ready' && p && (
        <>
          {p.alerts.map(a => <Message key={a.id} tone="error">🚌 {a.message} — suas avaliações estão pausadas até a organização encerrar a chamada.</Message>)}
          <Message tone="ok">{flash}</Message>
          {p.prizes.map(z => <Message key={z.id} tone="ok">🎁 Você ganhou: <b>{z.prize}</b>. {z.claimed_at ? 'Prêmio já retirado.' : `Retire em: ${z.pickup}.`}</Message>)}
          {view.name === 'evaluate' && <EvaluateForm token={view.token} onDone={done} onBack={() => setView({ name: 'home' })} />}
          {view.name === 'scan' && <Card title="Avaliar projeto"><Scanner onCode={t => setView({ name: 'evaluate', token: t })} onCancel={() => setView({ name: 'home' })} /></Card>}
          {view.name === 'map' && <ProjectMap onBack={() => setView({ name: 'home' })} />}
          {view.name === 'home' && (
            <>
              <div className="no-print flex flex-wrap gap-2">
                <Button onClick={() => { setFlash(null); setView({ name: 'scan' }) }} disabled={p.paused || p.event_status !== 'open'}>📷 Avaliar projeto</Button>
                <Button variant="secondary" onClick={() => setView({ name: 'map' })}>Onde estão os projetos?</Button>
              </div>
              {p.event_status !== 'open' && <Message tone="info">{p.event_status === 'draft' ? 'A mostra ainda não começou.' : 'A mostra foi encerrada. Obrigado pela visita!'}</Message>}
              <ProgressCard p={p} />
              <Notices eventId={p.event_id} version={version} />
              <Badges badges={p.badges} fresh={fresh} />
              <Card title="Projetos avaliados">
                {p.records.length ? (
                  <ul className="divide-y divide-slate-100">{p.records.map(r => <li key={r.project_id} className="py-2"><b>{r.project_code}</b> · {r.title} <span className="text-sm text-slate-600">({r.total} pts)</span></li>)}</ul>
                ) : <Empty>Nenhum projeto avaliado ainda.</Empty>}
              </Card>
              <p className="text-center text-xs text-slate-600">Guarde seu cartão: o código é a chave do seu passaporte. O passaporte não identifica você pelo nome.</p>
            </>
          )}
        </>
      )}
    </Page>
  )
}
