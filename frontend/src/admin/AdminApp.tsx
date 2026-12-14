/** Staff area: login, event selection and the management panels (role-aware). */
import { useCallback, useEffect, useState } from 'react'
import { ApiError, get, post } from '../api'
import { useEventStream } from '../hooks'
import type { EventInfo, Me } from '../types'
import { Button, Card, Loading, Message, Page, SelectInput, Tabs, TextInput } from '../ui'
import {
  CoursesPanel, MembersPanel, NoticesPanel, OverviewPanel, PassportsPanel, ProjectsPanel,
  RafflesPanel, RankingPanel, SchoolsPanel, UsersPanel, statusLabel,
} from './panels'

type Tab = 'overview' | 'passports' | 'schools' | 'projects' | 'courses' | 'ranking' | 'raffles' | 'notices' | 'members' | 'users'

function Login({ onOk }: { onOk: (m: Me) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  return (
    <Card title="Entrar na área da organização" className="mx-auto w-full max-w-md">
      <form className="flex flex-col gap-3" onSubmit={e => {
        e.preventDefault(); setBusy(true); setError(null)
        post<Me>('/auth/login', { email, password }).then(onOk).catch((x: ApiError) => setError(x.message)).finally(() => setBusy(false))
      }}>
        <TextInput label="E-mail" type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} required />
        <TextInput label="Senha" type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} required />
        <Message tone="error">{error}</Message>
        <Button type="submit" busy={busy}>Entrar</Button>
      </form>
    </Card>
  )
}

function PasswordForm({ onDone }: { onDone: () => void }) {
  const [cur, setCur] = useState('')
  const [next, setNext] = useState('')
  const [msg, setMsg] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)
  return (
    <Card title="Alterar senha" className="mx-auto w-full max-w-md">
      <form className="flex flex-col gap-3" onSubmit={e => {
        e.preventDefault()
        post('/auth/password', { current_password: cur, new_password: next })
          .then(() => { setMsg({ tone: 'ok', text: 'Senha alterada. Outras sessões foram encerradas.' }); setCur(''); setNext('') })
          .catch((x: ApiError) => setMsg({ tone: 'error', text: x.message }))
      }}>
        <TextInput label="Senha atual" type="password" autoComplete="current-password" value={cur} onChange={e => setCur(e.target.value)} required />
        <TextInput label="Nova senha" hint="Mínimo de 12 caracteres." type="password" autoComplete="new-password" minLength={12} value={next} onChange={e => setNext(e.target.value)} required />
        {msg && <Message tone={msg.tone}>{msg.text}</Message>}
        <div className="flex gap-2"><Button type="submit">Salvar</Button><Button variant="ghost" type="button" onClick={onDone}>Voltar</Button></div>
      </form>
    </Card>
  )
}

function CreateEvent({ onCreated }: { onCreated: (e: EventInfo) => void }) {
  const [slug, setSlug] = useState('')
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)
  return (
    <form className="mt-3 grid gap-2 sm:grid-cols-3 sm:items-end" onSubmit={e => {
      e.preventDefault()
      post<EventInfo>('/events', { slug, name }).then(onCreated).catch((x: ApiError) => setError(x.message))
    }}>
      <TextInput label="Nome do novo evento" value={name} onChange={e => setName(e.target.value)} required />
      <TextInput label="Identificador (slug)" hint="ex.: mostra-2027" pattern="[a-z0-9-]+" value={slug} onChange={e => setSlug(e.target.value)} required />
      <Button type="submit">Criar evento</Button>
      <div className="sm:col-span-3"><Message tone="error">{error}</Message></div>
    </form>
  )
}

export function AdminApp() {
  const [me, setMe] = useState<Me | null>(null)
  const [state, setState] = useState<'loading' | 'anon' | 'ready'>('loading')
  const [events, setEvents] = useState<EventInfo[]>([])
  const [eventId, setEventId] = useState<number | null>(() => Number(localStorage.getItem('md-admin-event')) || null)
  const [tab, setTab] = useState<Tab>('overview')
  const [pwd, setPwd] = useState(false)
  const [tick, setTick] = useState(0)

  const loadEvents = useCallback(() => get<EventInfo[]>('/events').then(list => {
    setEvents(list)
    setEventId(cur => (cur && list.some(e => e.id === cur) ? cur : list[0]?.id ?? null))
  }), [])
  const enter = useCallback((m: Me) => {
    if (m.kind !== 'user') { setState('anon'); return }
    setMe(m); setState('ready'); void loadEvents()
  }, [loadEvents])
  useEffect(() => { get<Me>('/auth/me').then(enter).catch(() => setState('anon')) }, [enter])
  useEffect(() => { if (eventId) localStorage.setItem('md-admin-event', String(eventId)) }, [eventId])
  const stream = useEventStream(state === 'ready' ? eventId : null, () => setTick(t => t + 1))

  const event = events.find(e => e.id === eventId) ?? null
  const superadmin = !!me?.user?.is_superadmin
  const roles = event?.my_roles ?? []
  const organizer = superadmin || roles.includes('organizer')
  const tabs: [Tab, string][] = organizer
    ? [['overview', 'Painel'], ['passports', 'Passaportes'], ['schools', 'Escolas e chamadas'], ['projects', 'Projetos'], ['courses', 'Cursos'],
       ['ranking', 'Ranking'], ['raffles', 'Sorteios'], ['notices', 'Avisos'], ['members', 'Equipe do evento'], ...(superadmin ? [['users', 'Usuários'] as [Tab, string]] : [])]
    : [['passports', 'Passaportes'], ['schools', 'Escolas e chamadas'], ['notices', 'Avisos']]
  const current: Tab = tabs.some(([t]) => t === tab) ? tab : tabs[0][0]
  const onEventChanged = (e: EventInfo) => { setEvents(list => list.some(x => x.id === e.id) ? list.map(x => x.id === e.id ? e : x) : [...list, e]); setEventId(e.id) }

  const header = (
    <header className="bg-brand-800 text-white">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-3 py-3 sm:px-5">
        <h1 className="text-lg font-semibold">Mostra em Descoberta · Organização</h1>
        {me?.user && (
          <div className="flex items-center gap-3 text-sm">
            <span>{me.user.display_name}</span>
            {stream !== 'live' && eventId && <span className="rounded bg-accent-500 px-2 py-0.5 text-slate-900">{stream === 'offline' ? 'sem tempo real' : 'conectando…'}</span>}
            <button className="underline" onClick={() => setPwd(true)}>Senha</button>
            <button className="underline" onClick={() => post('/auth/logout').finally(() => { setMe(null); setState('anon') })}>Sair</button>
          </div>
        )}
      </div>
    </header>
  )

  return (
    <Page header={header}>
      {state === 'loading' && <Loading />}
      {state === 'anon' && <Login onOk={enter} />}
      {state === 'ready' && pwd && <PasswordForm onDone={() => setPwd(false)} />}
      {state === 'ready' && !pwd && (
        <>
          <Card>
            <div className="flex flex-wrap items-end gap-3">
              <div className="min-w-64 flex-1">
                <SelectInput label="Evento" value={eventId ?? ''} onChange={e => setEventId(Number(e.target.value))}>
                  {!events.length && <option value="">Nenhum evento</option>}
                  {events.map(e => <option key={e.id} value={e.id}>{e.name} ({statusLabel[e.status]})</option>)}
                </SelectInput>
              </div>
            </div>
            {superadmin && <details className="mt-2"><summary className="cursor-pointer text-brand-700">Novo evento</summary><CreateEvent onCreated={onEventChanged} /></details>}
          </Card>
          {event && (
            <>
              <Tabs label="Seções" tabs={tabs} value={current} onChange={setTab} />
              <section aria-live="polite">
                {current === 'overview' && <OverviewPanel event={event} tick={tick} onChange={onEventChanged} />}
                {current === 'passports' && <PassportsPanel event={event} organizer={organizer} tick={tick} />}
                {current === 'schools' && <SchoolsPanel event={event} organizer={organizer} tick={tick} />}
                {current === 'projects' && <ProjectsPanel event={event} />}
                {current === 'courses' && <CoursesPanel event={event} />}
                {current === 'ranking' && <RankingPanel event={event} tick={tick} onChange={onEventChanged} />}
                {current === 'raffles' && <RafflesPanel event={event} />}
                {current === 'notices' && <NoticesPanel event={event} organizer={organizer} />}
                {current === 'members' && <MembersPanel event={event} />}
                {current === 'users' && superadmin && <UsersPanel />}
              </section>
            </>
          )}
        </>
      )}
    </Page>
  )
}
