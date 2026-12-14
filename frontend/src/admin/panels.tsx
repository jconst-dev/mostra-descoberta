/** Management panels. Every rule is enforced by the API; the UI only reflects it. */
import { useState, type ReactNode } from 'react'
import { ApiError, del, fmtTime, get, patch, post, put } from '../api'
import { useLoad } from '../hooks'
import type { EventInfo, Results } from '../types'
import { ResultsView } from '../team/TeamPage'
import { Button, Card, ConfirmButton, Empty, Loading, Message, SelectInput, Table, Tag, TextInput } from '../ui'

export const statusLabel: Record<EventInfo['status'], string> = { draft: 'rascunho', open: 'aberto', closed: 'encerrado', archived: 'arquivado' }
const base = (e: EventInfo) => `/events/${e.id}`
const dl = (e: EventInfo, path: string) => `/api/v1${base(e)}${path}`
const td = 'px-2 py-2 align-top'

/** Runs an action and reports its result; errors come from the API envelope. */
function useAction() {
  const [msg, setMsg] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<unknown>, ok?: string) => {
    setBusy(true); setMsg(null)
    try { await fn(); if (ok) setMsg({ tone: 'ok', text: ok }) } catch (e) { setMsg({ tone: 'error', text: e instanceof ApiError ? e.message : String(e) }) } finally { setBusy(false) }
  }
  const view: ReactNode = msg ? <Message tone={msg.tone}>{msg.text}</Message> : null
  return { run, busy, view, setMsg }
}

function Loaded<T>({ s, children }: { s: { data: T | null; error: ApiError | null; loading: boolean }; children: (d: T) => ReactNode }) {
  if (s.error) return <Message tone="error">{s.error.message}</Message>
  if (!s.data) return <Loading />
  return <>{children(s.data)}</>
}

/* ---------------------------------------------------------------- overview */

type Indicators = {
  passports: Record<string, number>; issued: number; activated: number; participants: number; completed: number
  completion_pct: number; completion_pct_of_activated: number; completion_target_pct: number
  evaluations: number; projects: number; projects_visited: number
  evaluations_by_hour: { hour: string; evaluations: number }[]; peak_hour: string | null
  score_distribution: Record<string, number>; by_course: { course: string; projects: number; evaluations: number }[]
}

function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return <div className="rounded-lg bg-slate-50 p-3 ring-1 ring-slate-200"><dt className="text-sm text-slate-600">{label}</dt><dd className="text-2xl font-bold text-brand-800">{value}</dd>{hint && <p className="text-xs text-slate-600">{hint}</p>}</div>
}

function Bars({ rows, label }: { rows: [string, number][]; label: string }) {
  const max = Math.max(1, ...rows.map(r => r[1]))
  return (
    <figure>
      <figcaption className="mb-1 font-medium">{label}</figcaption>
      <ul className="flex flex-col gap-1">
        {rows.map(([k, v]) => (
          <li key={k} className="grid grid-cols-[7rem_1fr_3rem] items-center gap-2 text-sm">
            <span className="truncate">{k}</span>
            <span className="h-3 rounded bg-brand-600" style={{ width: `${(v / max) * 100}%` }} aria-hidden />
            <span className="text-right tabular-nums">{v}</span>
          </li>
        ))}
        {!rows.length && <li><Empty>Sem dados ainda.</Empty></li>}
      </ul>
    </figure>
  )
}

const transitions: Record<EventInfo['status'], [EventInfo['status'], string][]> = {
  draft: [['open', 'Abrir evento'], ['archived', 'Arquivar']],
  open: [['closed', 'Encerrar evento']],
  closed: [['archived', 'Arquivar']],
  archived: [],
}

function SettingsCard({ event, onChange }: { event: EventInfo; onChange: (e: EventInfo) => void }) {
  const a = useAction()
  const [form, setForm] = useState({
    name: event.name, timezone: event.timezone, challenge_goal: String(event.challenge_goal), completion_target_pct: String(event.completion_target_pct),
    ranking_min_evaluations: String(event.ranking_min_evaluations), ranking_min_score: String(event.ranking_min_score), ranking_min_evaluations_for_score: String(event.ranking_min_evaluations_for_score),
  })
  const frozen = event.status === 'closed' || event.status === 'archived'
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value })
  return (
    <Card title="Configurações">
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={e => {
        e.preventDefault()
        const body: Record<string, unknown> = { name: form.name, timezone: form.timezone }
        if (!frozen) Object.assign(body, {
          challenge_goal: Number(form.challenge_goal), completion_target_pct: Number(form.completion_target_pct),
          ranking_min_evaluations: Number(form.ranking_min_evaluations), ranking_min_score: form.ranking_min_score,
          ranking_min_evaluations_for_score: Number(form.ranking_min_evaluations_for_score),
        })
        void a.run(() => patch<EventInfo>(base(event), body).then(onChange), 'Configurações salvas.')
      }}>
        <TextInput label="Nome" value={form.name} onChange={set('name')} required />
        <TextInput label="Fuso horário" value={form.timezone} onChange={set('timezone')} required />
        <TextInput label="Meta do desafio (projetos)" type="number" min={1} max={100} value={form.challenge_goal} onChange={set('challenge_goal')} disabled={frozen} />
        <TextInput label="Meta de conclusão (%)" type="number" min={0} max={100} value={form.completion_target_pct} onChange={set('completion_target_pct')} disabled={frozen} />
        <TextInput label="Ranking: mínimo de avaliações" type="number" min={1} value={form.ranking_min_evaluations} onChange={set('ranking_min_evaluations')} disabled={frozen} />
        <TextInput label="Ranking: média mínima" type="number" min={1} max={5} step="0.01" value={form.ranking_min_score} onChange={set('ranking_min_score')} disabled={frozen} />
        <TextInput label="Ranking: avaliações exigidas para a média" type="number" min={1} value={form.ranking_min_evaluations_for_score} onChange={set('ranking_min_evaluations_for_score')} disabled={frozen} />
        <div className="flex items-end"><Button type="submit" busy={a.busy}>Salvar</Button></div>
      </form>
      {frozen && <p className="mt-2 text-sm text-slate-600">Evento encerrado: metas e regras de ranking estão congeladas.</p>}
    </Card>
  )
}

export function OverviewPanel({ event, tick, onChange }: { event: EventInfo; tick: number; onChange: (e: EventInfo) => void }) {
  const s = useLoad(() => get<Indicators>(`${base(event)}/reports/indicators`), [event.id, tick])
  const a = useAction()
  const [dup, setDup] = useState({ slug: '', name: '' })
  return (
    <div className="flex flex-col gap-4">
      <Card title="Indicadores">
        <Loaded s={s}>{d => (
          <>
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <Stat label="Passaportes emitidos" value={d.issued} />
              <Stat label="Ativados" value={d.activated} hint={`${d.participants} avaliaram ao menos 1 projeto`} />
              <Stat label="Concluíram o desafio" value={`${d.completed}`} hint={`${d.completion_pct}% dos emitidos (meta ${d.completion_target_pct}%)`} />
              <Stat label="Avaliações" value={d.evaluations} hint={`${d.projects_visited}/${d.projects} projetos visitados`} />
            </dl>
            <div className="mt-4 grid gap-4 md:grid-cols-2">
              <Bars label={`Avaliações por hora${d.peak_hour ? ` (pico: ${d.peak_hour})` : ''}`} rows={d.evaluations_by_hour.map(h => [h.hour.slice(11), h.evaluations])} />
              <Bars label="Distribuição das notas" rows={Object.entries(d.score_distribution)} />
              <Bars label="Avaliações por curso" rows={d.by_course.map(c => [c.course, c.evaluations])} />
              <Bars label="Passaportes por situação" rows={Object.entries(d.passports)} />
            </div>
          </>
        )}</Loaded>
      </Card>
      <Card title={<>Situação do evento <Tag>{statusLabel[event.status]}</Tag></>}>
        <p className="mb-2 text-slate-700">Rascunho → aberto → encerrado → arquivado. Após o encerramento, as regras que afetam resultados ficam congeladas.</p>
        <div className="flex flex-wrap gap-2">
          {transitions[event.status].map(([to, label]) => (
            <ConfirmButton key={to} label={label} variant={to === 'open' ? 'primary' : 'danger'} busy={a.busy}
              onConfirm={() => a.run(() => post<EventInfo>(`${base(event)}/status`, { status: to }).then(onChange), 'Situação atualizada.')} />
          ))}
        </div>
        {a.view}
      </Card>
      <SettingsCard key={JSON.stringify(event)} event={event} onChange={onChange} />
      <Card title="Duplicar para uma nova edição">
        <p className="mb-2 text-slate-700">Copia cursos, escolas, turmas, projetos, critérios e configurações. Não copia passaportes, avaliações, sorteios nem avisos.</p>
        <form className="grid gap-2 sm:grid-cols-3 sm:items-end" onSubmit={e => { e.preventDefault(); void a.run(() => post<EventInfo>(`${base(event)}/duplicate`, dup).then(onChange), 'Evento duplicado.') }}>
          <TextInput label="Nome" value={dup.name} onChange={e => setDup({ ...dup, name: e.target.value })} required />
          <TextInput label="Identificador (slug)" pattern="[a-z0-9-]+" value={dup.slug} onChange={e => setDup({ ...dup, slug: e.target.value })} required />
          <Button type="submit" variant="secondary" busy={a.busy}>Duplicar</Button>
        </form>
      </Card>
    </div>
  )
}

/* ---------------------------------------------------------------- passports */

type PassportRow = { id: number; code: string; status: string; school_id: number | null; class_id: number | null; created_at: string; delivered_at: string | null; activated_at: string | null; revoked_at: string | null; reserved_until: string | null; reserved_by_me: boolean }
type SchoolRow = { id: number; name: string; passports: number; classes: { id: number; name: string; passports: number }[]; alerts: AlertRow[] }
type AlertRow = { id: number; school_id: number; class_id: number | null; school: string | null; school_class: string | null; message: string; created_at: string; ended_at: string | null }
const pStatus: Record<string, [string, 'info' | 'ok' | 'warn' | 'error']> = { issued: ['emitido', 'info'], delivered: ['entregue', 'warn'], activated: ['ativado', 'ok'], revoked: ['revogado', 'error'] }

function ProfilePicker({ schools, value, onChange }: { schools: SchoolRow[]; value: { school_id: number | null; class_id: number | null }; onChange: (v: { school_id: number | null; class_id: number | null }) => void }) {
  const school = schools.find(s => s.id === value.school_id)
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      <SelectInput label="Perfil" value={value.school_id ?? ''} onChange={e => onChange({ school_id: e.target.value ? Number(e.target.value) : null, class_id: null })}>
        <option value="">Visitante avulso</option>
        {schools.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
      </SelectInput>
      {school && (
        <SelectInput label="Turma" value={value.class_id ?? ''} onChange={e => onChange({ ...value, class_id: e.target.value ? Number(e.target.value) : null })} required={school.classes.length > 0}>
          <option value="">{school.classes.length ? 'Selecione a turma' : 'Sem turmas cadastradas'}</option>
          {school.classes.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </SelectInput>
      )}
    </div>
  )
}

export function PassportsPanel({ event, organizer, tick }: { event: EventInfo; organizer: boolean; tick: number }) {
  const [filter, setFilter] = useState({ status: '', q: '', offset: 0 })
  const list = useLoad(() => {
    const qs = new URLSearchParams({ limit: '50', offset: String(filter.offset) })
    if (filter.status) qs.set('status', filter.status)
    if (filter.q) qs.set('q', filter.q)
    return get<{ items: PassportRow[]; total: number }>(`${base(event)}/passports?${qs}`)
  }, [event.id, filter, tick])
  const schools = useLoad(() => get<SchoolRow[]>(`${base(event)}/schools`), [event.id])
  const [current, setCurrent] = useState<PassportRow | null>(null)
  const [profile, setProfile] = useState<{ school_id: number | null; class_id: number | null }>({ school_id: null, class_id: null })
  const [qty, setQty] = useState('50')
  const [lookup, setLookup] = useState('')
  const a = useAction()
  const names = new Map((schools.data ?? []).map(s => [s.id, s.name]))

  return (
    <div className="flex flex-col gap-4">
      <Card title="Entrega de passaportes">
        <p className="mb-2 text-slate-700">“Próximo” reserva um cartão emitido por alguns minutos só para você — dois atendentes nunca recebem o mesmo.</p>
        <div className="flex flex-wrap gap-2">
          <Button busy={a.busy} onClick={() => a.run(() => post<PassportRow>(`${base(event)}/passports/next`).then(p => { setCurrent(p); setProfile({ school_id: null, class_id: null }) }))}>Próximo passaporte</Button>
          <form className="flex items-end gap-2" onSubmit={e => { e.preventDefault(); void a.run(() => get<PassportRow>(`${base(event)}/passports/by-code/${encodeURIComponent(lookup)}`).then(setCurrent)) }}>
            <TextInput label="Buscar por código" value={lookup} onChange={e => setLookup(e.target.value)} placeholder="MD-…" />
            <Button variant="secondary" type="submit">Buscar</Button>
          </form>
        </div>
        {a.view}
        {current && (
          <div className="mt-3 rounded-lg bg-brand-50 p-3">
            <p className="font-mono text-2xl font-bold">{current.code} <Tag tone={pStatus[current.status][1]}>{pStatus[current.status][0]}</Tag></p>
            {current.reserved_until && <p className="text-sm text-slate-600">Reservado até {fmtTime(current.reserved_until, event.timezone)}{current.reserved_by_me ? ' (por você)' : ' (por outra pessoa)'}</p>}
            {current.status !== 'revoked' && schools.data && (
              <div className="mt-2 flex flex-col gap-2">
                <ProfilePicker schools={schools.data} value={profile} onChange={setProfile} />
                <div className="flex flex-wrap gap-2">
                  {current.status === 'issued'
                    ? <Button busy={a.busy} onClick={() => a.run(() => post<PassportRow>(`${base(event)}/passports/${current.id}/delivery`, profile).then(p => { setCurrent(null); list.reload(); return p }), `Passaporte ${current.code} entregue.`)}>Confirmar entrega</Button>
                    : <Button variant="secondary" busy={a.busy} onClick={() => a.run(() => put<PassportRow>(`${base(event)}/passports/${current.id}/profile`, profile).then(setCurrent), 'Perfil atualizado.')}>Atualizar perfil</Button>}
                  {current.reserved_by_me && <Button variant="ghost" onClick={() => a.run(() => del(`${base(event)}/passports/${current.id}/reservation`).then(() => setCurrent(null)), 'Reserva liberada.')}>Liberar reserva</Button>}
                  {organizer && <ConfirmButton label="Revogar (perdido)" onConfirm={() => a.run(() => post<PassportRow>(`${base(event)}/passports/${current.id}/revocation`, { reason: 'perdido' }).then(setCurrent), 'Passaporte revogado.')} />}
                </div>
              </div>
            )}
          </div>
        )}
      </Card>
      {organizer && (
        <Card title="Emissão e impressão">
          <form className="flex flex-wrap items-end gap-2" onSubmit={e => { e.preventDefault(); void a.run(() => post(`${base(event)}/passports`, { quantity: Number(qty) }).then(() => list.reload()), `${qty} passaporte(s) emitido(s).`) }}>
            <TextInput label="Quantidade" type="number" min={1} max={500} value={qty} onChange={e => setQty(e.target.value)} />
            <Button type="submit" busy={a.busy}>Emitir</Button>
            <a className="px-2 py-2 text-brand-700 underline" href={dl(event, '/print/passports.pdf?status=issued')}>Imprimir cartões emitidos (PDF)</a>
          </form>
          <p className="mt-2 text-sm text-slate-600">Cada cartão traz um QR que abre o passaporte direto no celular. O código não é exibido em listas públicas.</p>
        </Card>
      )}
      <Card title="Passaportes">
        <div className="mb-2 flex flex-wrap items-end gap-2">
          <SelectInput label="Situação" value={filter.status} onChange={e => setFilter({ ...filter, status: e.target.value, offset: 0 })}>
            <option value="">Todas</option>{Object.entries(pStatus).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}
          </SelectInput>
          <TextInput label="Código contém" value={filter.q} onChange={e => setFilter({ ...filter, q: e.target.value, offset: 0 })} />
        </div>
        <Loaded s={list}>{d => (
          <>
            <Table head={['Código', 'Situação', 'Perfil', 'Entregue', 'Ativado']} caption="Passaportes">
              {d.items.map(p => (
                <tr key={p.id}>
                  <td className={`${td} font-mono`}><button className="underline" onClick={() => setCurrent(p)}>{p.code}</button></td>
                  <td className={td}><Tag tone={pStatus[p.status][1]}>{pStatus[p.status][0]}</Tag>{p.reserved_until && <Tag>reservado</Tag>}</td>
                  <td className={td}>{p.school_id ? names.get(p.school_id) : '—'}</td>
                  <td className={td}>{fmtTime(p.delivered_at, event.timezone)}</td>
                  <td className={td}>{fmtTime(p.activated_at, event.timezone)}</td>
                </tr>
              ))}
            </Table>
            <div className="mt-2 flex items-center gap-2 text-sm">
              <Button variant="ghost" disabled={filter.offset === 0} onClick={() => setFilter({ ...filter, offset: Math.max(0, filter.offset - 50) })}>Anterior</Button>
              <span>{d.total ? `${filter.offset + 1}–${Math.min(d.total, filter.offset + 50)} de ${d.total}` : 'Nenhum'}</span>
              <Button variant="ghost" disabled={filter.offset + 50 >= d.total} onClick={() => setFilter({ ...filter, offset: filter.offset + 50 })}>Próxima</Button>
            </div>
          </>
        )}</Loaded>
      </Card>
    </div>
  )
}

/* ---------------------------------------------------------------- schools & bus calls */

export function SchoolsPanel({ event, organizer, tick }: { event: EventInfo; organizer: boolean; tick: number }) {
  const s = useLoad(() => get<SchoolRow[]>(`${base(event)}/schools`), [event.id, tick])
  const alerts = useLoad(() => get<AlertRow[]>(`${base(event)}/alerts`), [event.id, tick])
  const [name, setName] = useState('')
  const [cls, setCls] = useState<Record<number, string>>({})
  const [call, setCall] = useState<{ school_id: number | null; class_id: number | null; message: string }>({ school_id: null, class_id: null, message: '' })
  const a = useAction()
  const reload = () => { void s.reload(); void alerts.reload() }
  const active = (alerts.data ?? []).filter(x => !x.ended_at)
  return (
    <div className="flex flex-col gap-4">
      <Card title="Chamadas de ônibus">
        <p className="mb-2 text-slate-700">Enquanto a chamada estiver ativa, os passaportes da escola (ou turma) ficam com avaliações pausadas.</p>
        {active.map(x => (
          <div key={x.id} className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-red-50 p-3">
            <span>🚌 <b>{x.school}{x.school_class ? ` · ${x.school_class}` : ''}</b> — {x.message} <span className="text-sm text-slate-600">({fmtTime(x.created_at, event.timezone)})</span></span>
            {organizer && <Button variant="secondary" onClick={() => a.run(() => post(`${base(event)}/alerts/${x.id}/end`).then(reload), 'Chamada encerrada.')}>Encerrar chamada</Button>}
          </div>
        ))}
        {!active.length && <Empty>Nenhuma chamada ativa.</Empty>}
        {organizer && s.data && (
          <form className="mt-3 flex flex-col gap-2" onSubmit={e => { e.preventDefault(); void a.run(() => post(`${base(event)}/alerts`, call).then(reload), 'Chamada enviada.') }}>
            <ProfilePicker schools={s.data} value={call} onChange={v => setCall({ ...call, ...v })} />
            <TextInput label="Mensagem" value={call.message} onChange={e => setCall({ ...call, message: e.target.value })} placeholder="O ônibus está saindo. Dirija-se à entrada." maxLength={300} />
            <div><Button type="submit" variant="danger" disabled={!call.school_id} busy={a.busy}>Chamar</Button></div>
          </form>
        )}
        {a.view}
      </Card>
      <Card title="Escolas e turmas">
        <Loaded s={s}>{list => (
          <ul className="flex flex-col gap-3">
            {list.map(sc => (
              <li key={sc.id} className="rounded-lg p-3 ring-1 ring-slate-200">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="font-medium">{sc.name} <span className="text-sm text-slate-600">· {sc.passports} passaporte(s)</span></p>
                  {organizer && <ConfirmButton label="Excluir escola" onConfirm={() => a.run(() => del(`${base(event)}/schools/${sc.id}`).then(reload), 'Escola excluída.')} />}
                </div>
                <ul className="mt-1 flex flex-wrap gap-2">
                  {sc.classes.map(c => (
                    <li key={c.id} className="flex items-center gap-1 rounded bg-slate-100 px-2 py-1 text-sm">{c.name} ({c.passports})
                      {organizer && <button aria-label={`Excluir turma ${c.name}`} className="text-red-700" onClick={() => a.run(() => del(`${base(event)}/schools/${sc.id}/classes/${c.id}`).then(reload), 'Turma excluída.')}>×</button>}
                    </li>
                  ))}
                </ul>
                {organizer && (
                  <form className="mt-2 flex items-end gap-2" onSubmit={e => { e.preventDefault(); void a.run(() => post(`${base(event)}/schools/${sc.id}/classes`, { name: cls[sc.id] ?? '' }).then(() => { setCls({ ...cls, [sc.id]: '' }); reload() })) }}>
                    <TextInput label="Nova turma" value={cls[sc.id] ?? ''} onChange={e => setCls({ ...cls, [sc.id]: e.target.value })} required />
                    <Button type="submit" variant="secondary">Adicionar</Button>
                  </form>
                )}
              </li>
            ))}
            {!list.length && <Empty>Nenhuma escola cadastrada.</Empty>}
          </ul>
        )}</Loaded>
        {organizer && (
          <form className="mt-3 flex items-end gap-2" onSubmit={e => { e.preventDefault(); void a.run(() => post(`${base(event)}/schools`, { name }).then(() => { setName(''); reload() }), 'Escola cadastrada.') }}>
            <TextInput label="Nova escola" value={name} onChange={e => setName(e.target.value)} required />
            <Button type="submit">Cadastrar</Button>
          </form>
        )}
      </Card>
    </div>
  )
}

/* ---------------------------------------------------------------- projects */

type CourseRow = { id: number; name: string; projects: number }
type ProjectRow = { id: number; code: string; title: string; team_name: string; summary: string; location: string; course_id: number | null; is_active: boolean; scheme: { version: number; criteria: { label: string; weight: string }[] } | null; stand_token: string | null; has_team_access: boolean | null }
type ProjectForm = { code: string; title: string; team_name: string; summary: string; location: string; course_id: string; criteria: string }
const emptyProject: ProjectForm = { code: '', title: '', team_name: '', summary: '', location: '', course_id: '', criteria: 'Criatividade\nClareza da apresentação\nRelevância' }

function ProjectEditor({ event, courses, initial, editing, onSaved, onCancel }: { event: EventInfo; courses: CourseRow[]; initial: ProjectForm; editing: number | null; onSaved: () => void; onCancel: () => void }) {
  const [f, setF] = useState(initial)
  const a = useAction()
  const set = (k: keyof ProjectForm) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value })
  const submit = () => {
    const criteria = f.criteria.split('\n').map(l => l.trim()).filter(Boolean).map(l => {
      const m = l.match(/^(.*?)\s*\|\s*(\d+(?:[.,]\d+)?)$/)
      return m ? { label: m[1], weight: m[2].replace(',', '.') } : { label: l, weight: '1' }
    })
    const body = { title: f.title, team_name: f.team_name, summary: f.summary, location: f.location, course_id: f.course_id ? Number(f.course_id) : null, criteria }
    return editing ? patch(`${base(event)}/projects/${editing}`, body) : post(`${base(event)}/projects`, { ...body, code: f.code })
  }
  return (
    <Card title={editing ? `Editar ${f.code}` : 'Novo projeto'}>
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={e => { e.preventDefault(); void a.run(() => submit().then(onSaved)) }}>
        <TextInput label="Código" value={f.code} onChange={set('code')} disabled={!!editing} required maxLength={20} />
        <TextInput label="Título" value={f.title} onChange={set('title')} required maxLength={160} />
        <TextInput label="Equipe" hint="Público. Evite nomes completos de estudantes (muitos são menores de idade)." value={f.team_name} onChange={set('team_name')} maxLength={160} />
        <TextInput label="Local (sala, bloco, estande)" value={f.location} onChange={set('location')} maxLength={200} />
        <SelectInput label="Curso" value={f.course_id} onChange={set('course_id')}>
          <option value="">Sem curso</option>{courses.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </SelectInput>
        <label className="flex flex-col gap-1 sm:col-span-2"><span className="font-medium">Resumo</span>
          <textarea className="rounded-lg border border-slate-300 p-2" rows={2} maxLength={2000} value={f.summary} onChange={set('summary')} /></label>
        <label className="flex flex-col gap-1 sm:col-span-2"><span className="font-medium">Critérios (um por linha; peso opcional com “| 2”)</span>
          <textarea className="rounded-lg border border-slate-300 p-2 font-mono" rows={4} value={f.criteria} onChange={set('criteria')} required />
          <span className="text-sm text-slate-600">Alterar critérios cria uma nova versão; avaliações antigas permanecem ligadas à versão original.</span></label>
        <div className="flex gap-2 sm:col-span-2"><Button type="submit" busy={a.busy}>Salvar</Button><Button variant="ghost" type="button" onClick={onCancel}>Cancelar</Button></div>
      </form>
      {a.view}
    </Card>
  )
}

export function ProjectsPanel({ event }: { event: EventInfo }) {
  const s = useLoad(() => get<ProjectRow[]>(`${base(event)}/projects`), [event.id])
  const courses = useLoad(() => get<CourseRow[]>(`${base(event)}/courses`), [event.id])
  const [edit, setEdit] = useState<{ id: number | null; form: ProjectForm } | null>(null)
  const [secret, setSecret] = useState<{ code: string; token: string } | null>(null)
  const [results, setResults] = useState<Results | null>(null)
  const a = useAction()
  const courseName = new Map((courses.data ?? []).map(c => [c.id, c.name]))
  if (edit) return <ProjectEditor event={event} courses={courses.data ?? []} initial={edit.form} editing={edit.id} onCancel={() => setEdit(null)} onSaved={() => { setEdit(null); void s.reload() }} />
  if (results) return <div className="flex flex-col gap-3"><div><Button variant="ghost" onClick={() => setResults(null)}>← Voltar aos projetos</Button></div><ResultsView r={results} /></div>
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => setEdit({ id: null, form: emptyProject })}>Novo projeto</Button>
        <a className="px-2 py-2 text-brand-700 underline" href={dl(event, '/print/posters.pdf')}>Imprimir cartazes com QR (PDF)</a>
      </div>
      {secret && (
        <Message tone="warn">Código de acesso da equipe <b>{secret.code}</b>: <span className="font-mono">{secret.token}</span> — link: <span className="font-mono break-all">{`${location.origin}/equipe#t=${secret.token}`}</span>. Ele não será exibido novamente.
          <button className="ml-2 underline" onClick={() => setSecret(null)}>Ocultar</button></Message>
      )}
      {a.view}
      <Card title="Projetos">
        <Loaded s={s}>{list => (
          <Table head={['Código', 'Projeto', 'Curso / local', 'Critérios', 'Ações']} caption="Projetos">
            {list.map(p => (
              <tr key={p.id} className={p.is_active ? '' : 'opacity-60'}>
                <td className={`${td} font-mono`}>{p.code}{!p.is_active && <Tag tone="warn">arquivado</Tag>}</td>
                <td className={td}><b>{p.title}</b><br /><span className="text-slate-600">{p.team_name}</span></td>
                <td className={td}>{p.course_id ? courseName.get(p.course_id) : 'Sem curso'}<br /><span className="text-slate-600">{p.location}</span></td>
                <td className={td}>v{p.scheme?.version} · {p.scheme?.criteria.length ?? 0}<br /><span className="font-mono text-xs">estande {p.stand_token}</span></td>
                <td className={`${td} flex flex-wrap gap-1`}>
                  <Button variant="ghost" onClick={() => setEdit({ id: p.id, form: { code: p.code, title: p.title, team_name: p.team_name, summary: p.summary, location: p.location, course_id: p.course_id ? String(p.course_id) : '', criteria: (p.scheme?.criteria ?? []).map(c => Number(c.weight) === 1 ? c.label : `${c.label} | ${c.weight}`).join('\n') } })}>Editar</Button>
                  <Button variant="ghost" onClick={() => a.run(() => get<Results>(`${base(event)}/projects/${p.id}/results`).then(setResults))}>Resultados</Button>
                  <ConfirmButton label={p.has_team_access ? 'Novo código da equipe' : 'Gerar código da equipe'} variant="primary" onConfirm={() => a.run(() => post<{ team_token: string }>(`${base(event)}/projects/${p.id}/team-token`).then(r => { setSecret({ code: p.code, token: r.team_token }); void s.reload() }))} />
                  <ConfirmButton label="Novo QR do estande" variant="primary" onConfirm={() => a.run(() => post(`${base(event)}/projects/${p.id}/stand-token`).then(() => s.reload()), 'QR antigo invalidado. Reimprima o cartaz.')} />
                  <Button variant="ghost" onClick={() => a.run(() => patch(`${base(event)}/projects/${p.id}`, { is_active: !p.is_active }).then(() => s.reload()))}>{p.is_active ? 'Arquivar' : 'Reativar'}</Button>
                  <ConfirmButton label="Excluir" onConfirm={() => a.run(() => del(`${base(event)}/projects/${p.id}`).then(() => s.reload()), 'Projeto excluído.')} />
                </td>
              </tr>
            ))}
          </Table>
        )}</Loaded>
        <p className="mt-2 text-sm text-slate-600">Projetos com avaliações não podem ser excluídos: arquive-os para preservar o histórico.</p>
      </Card>
    </div>
  )
}

/* ---------------------------------------------------------------- courses */

export function CoursesPanel({ event }: { event: EventInfo }) {
  const s = useLoad(() => get<CourseRow[]>(`${base(event)}/courses`), [event.id])
  const [name, setName] = useState('')
  const [rename, setRename] = useState<Record<number, string>>({})
  const a = useAction()
  return (
    <Card title="Cursos">
      <Loaded s={s}>{list => (
        <ul className="flex flex-col gap-2">
          {list.map(c => (
            <li key={c.id} className="flex flex-wrap items-end gap-2">
              <TextInput label={`Curso (${c.projects} projeto(s))`} value={rename[c.id] ?? c.name} onChange={e => setRename({ ...rename, [c.id]: e.target.value })} />
              <Button variant="secondary" onClick={() => a.run(() => patch(`${base(event)}/courses/${c.id}`, { name: rename[c.id] ?? c.name }).then(() => s.reload()), 'Curso renomeado.')}>Salvar</Button>
              <ConfirmButton label="Excluir" onConfirm={() => a.run(() => del(`${base(event)}/courses/${c.id}`).then(() => s.reload()), 'Curso excluído; projetos ficaram sem curso.')} />
            </li>
          ))}
          {!list.length && <Empty>Nenhum curso cadastrado.</Empty>}
        </ul>
      )}</Loaded>
      <form className="mt-3 flex items-end gap-2" onSubmit={e => { e.preventDefault(); void a.run(() => post(`${base(event)}/courses`, { name }).then(() => { setName(''); void s.reload() }), 'Curso cadastrado.') }}>
        <TextInput label="Novo curso" value={name} onChange={e => setName(e.target.value)} required />
        <Button type="submit">Cadastrar</Button>
      </form>
      {a.view}
    </Card>
  )
}

/* ---------------------------------------------------------------- ranking */

type RankRow = { project_id: number; code: string; title: string; team_name: string; course: string | null; evaluations: number; total_points: number; mean: number | null; by_evaluations: boolean; by_score: boolean; eligible: boolean; position: number | null }
type Ranking = { policy: string; min_evaluations: number; min_score: string; min_evaluations_for_score: number; published: boolean; rows: RankRow[] }

export function RankingPanel({ event, tick, onChange }: { event: EventInfo; tick: number; onChange: (e: EventInfo) => void }) {
  const [course, setCourse] = useState('')
  const courses = useLoad(() => get<CourseRow[]>(`${base(event)}/courses`), [event.id])
  const s = useLoad(() => {
    const qs = course === 'none' ? '?without_course=true' : course ? `?course_id=${course}` : ''
    return get<Ranking>(`${base(event)}/ranking${qs}`)
  }, [event.id, course, tick])
  const a = useAction()
  return (
    <div className="flex flex-col gap-4">
      <Card title="Ranking dos projetos" actions={
        <ConfirmButton variant="primary" label={event.results_published ? 'Ocultar resultados' : 'Divulgar resultados'}
          onConfirm={() => a.run(() => post<EventInfo>(`${base(event)}/results-publication`, { published: !event.results_published }).then(onChange))} />
      }>
        {a.view}
        <div className="mb-3 flex flex-wrap items-end gap-3">
          <SelectInput label="Curso" value={course} onChange={e => setCourse(e.target.value)}>
            <option value="">Geral</option><option value="none">Sem curso</option>
            {(courses.data ?? []).map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </SelectInput>
          <span className="text-sm text-slate-700">Exportar: {(['csv', 'xlsx', 'pdf'] as const).map(f => <a key={f} className="mr-2 text-brand-700 underline" href={dl(event, `/exports/ranking.${f}`)}>{f.toUpperCase()}</a>)}</span>
        </div>
        <Loaded s={s}>{r => (
          <>
            <p className="mb-2 text-sm text-slate-600">Elegível com ≥ {r.min_evaluations} avaliações, ou média ≥ {r.min_score} com ≥ {r.min_evaluations_for_score} avaliações. Empates dividem a posição. Política: {r.policy}. {r.published ? 'Divulgado.' : 'Não divulgado.'}</p>
            <Table head={['Pos.', 'Projeto', 'Curso', 'Avaliações', 'Pontos', 'Média']} caption="Ranking">
              {r.rows.map(x => (
                <tr key={x.project_id} className={x.eligible ? '' : 'text-slate-500'}>
                  <td className={`${td} font-bold`}>{x.position ?? '—'}</td>
                  <td className={td}><b>{x.code}</b> · {x.title}</td>
                  <td className={td}>{x.course ?? 'Sem curso'}</td>
                  <td className={td}>{x.evaluations}</td>
                  <td className={td}>{x.total_points}</td>
                  <td className={td}>{x.mean?.toFixed(2) ?? '—'}{!x.eligible && <Tag tone="warn">não elegível</Tag>}</td>
                </tr>
              ))}
            </Table>
          </>
        )}</Loaded>
      </Card>
      <Card title="Outras exportações">
        {(['evaluations', 'projects', 'passports'] as const).map(d => (
          <p key={d}>{({ evaluations: 'Avaliações', projects: 'Projetos', passports: 'Passaportes' })[d]}: {(['csv', 'xlsx'] as const).map(f => <a key={f} className="mr-2 text-brand-700 underline" href={dl(event, `/exports/${d}.${f}`)}>{f.toUpperCase()}</a>)}</p>
        ))}
        <p className="mt-2 text-sm text-slate-600">As exportações não contêm dados pessoais de visitantes.</p>
      </Card>
    </div>
  )
}

/* ---------------------------------------------------------------- raffles */

type Draw = { id: number; prize: string; pickup: string; winner_code: string; school: string | null; school_class: string | null; eligible_count: number; created_at: string; claimed_at: string | null }

export function RafflesPanel({ event }: { event: EventInfo }) {
  const s = useLoad(() => get<{ eligible: number; draws: Draw[] }>(`${base(event)}/raffles`), [event.id])
  const [f, setF] = useState({ prize: '', pickup: '' })
  const a = useAction()
  return (
    <Card title="Sorteios">
      <Loaded s={s}>{d => (
        <>
          <p className="mb-2">Participam passaportes que concluíram o desafio e ainda não ganharam: <b>{d.eligible}</b>.</p>
          <form className="grid gap-2 sm:grid-cols-3 sm:items-end" onSubmit={e => { e.preventDefault(); void a.run(() => post<Draw>(`${base(event)}/raffles`, { prize: f.prize, ...(f.pickup ? { pickup: f.pickup } : {}) }).then(w => { setF({ prize: '', pickup: '' }); void s.reload(); a.setMsg({ tone: 'ok', text: `Ganhador: ${w.winner_code}` }) })) }}>
            <TextInput label="Prêmio" value={f.prize} onChange={e => setF({ ...f, prize: e.target.value })} required maxLength={120} />
            <TextInput label="Local de retirada (opcional)" value={f.pickup} onChange={e => setF({ ...f, pickup: e.target.value })} maxLength={200} />
            <Button type="submit" busy={a.busy} disabled={!d.eligible}>Sortear</Button>
          </form>
          {a.view}
          <Table head={['Prêmio', 'Ganhador', 'Perfil', 'Sorteado', 'Retirada']} caption="Sorteios realizados">
            {d.draws.map(x => (
              <tr key={x.id}>
                <td className={td}>{x.prize}<br /><span className="text-xs text-slate-600">entre {x.eligible_count}</span></td>
                <td className={`${td} font-mono`}>{x.winner_code}</td>
                <td className={td}>{x.school ?? 'Avulso'}{x.school_class ? ` · ${x.school_class}` : ''}</td>
                <td className={td}>{fmtTime(x.created_at, event.timezone)}</td>
                <td className={td}>{x.claimed_at
                  ? <>{fmtTime(x.claimed_at, event.timezone)} <Button variant="ghost" onClick={() => a.run(() => del(`${base(event)}/raffles/${x.id}/claim`).then(() => s.reload()))}>Desfazer</Button></>
                  : <Button variant="secondary" onClick={() => a.run(() => post(`${base(event)}/raffles/${x.id}/claim`).then(() => s.reload()))}>Marcar retirado</Button>}</td>
              </tr>
            ))}
          </Table>
        </>
      )}</Loaded>
    </Card>
  )
}

/* ---------------------------------------------------------------- notices */

type NoticeRow = { id: number; audience: string; title: string; body: string; school_id: number | null; class_id: number | null; created_at: string; expires_at: string | null }
const audiences: Record<string, string> = { all: 'Todos', visitors: 'Visitantes', staff: 'Organização', teams: 'Equipes', school: 'Uma escola/turma' }

export function NoticesPanel({ event, organizer }: { event: EventInfo; organizer: boolean }) {
  const s = useLoad(() => get<NoticeRow[]>(`${base(event)}/notifications${organizer ? '' : '/inbox'}`), [event.id, organizer])
  const schools = useLoad(() => (organizer ? get<SchoolRow[]>(`${base(event)}/schools`) : Promise.resolve([] as SchoolRow[])), [event.id, organizer])
  const [f, setF] = useState<{ audience: string; title: string; body: string; school_id: number | null; class_id: number | null }>({ audience: 'all', title: '', body: '', school_id: null, class_id: null })
  const a = useAction()
  return (
    <Card title="Avisos">
      {organizer && (
        <form className="mb-4 flex flex-col gap-2" onSubmit={e => {
          e.preventDefault()
          const body = { ...f, school_id: f.audience === 'school' ? f.school_id : null, class_id: f.audience === 'school' ? f.class_id : null }
          void a.run(() => post(`${base(event)}/notifications`, body).then(() => { setF({ ...f, title: '', body: '' }); void s.reload() }), 'Aviso enviado.')
        }}>
          <SelectInput label="Para quem" value={f.audience} onChange={e => setF({ ...f, audience: e.target.value })}>
            {Object.entries(audiences).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </SelectInput>
          {f.audience === 'school' && schools.data && <ProfilePicker schools={schools.data} value={f} onChange={v => setF({ ...f, ...v })} />}
          <TextInput label="Título" value={f.title} onChange={e => setF({ ...f, title: e.target.value })} required maxLength={120} />
          <label className="flex flex-col gap-1"><span className="font-medium">Mensagem</span>
            <textarea className="rounded-lg border border-slate-300 p-2" rows={3} maxLength={1000} value={f.body} onChange={e => setF({ ...f, body: e.target.value })} /></label>
          <p className="text-sm text-slate-600">Nunca envie senhas, códigos de passaporte ou de equipe em avisos.</p>
          <div><Button type="submit" busy={a.busy}>Enviar aviso</Button></div>
        </form>
      )}
      {a.view}
      <Loaded s={s}>{list => (
        <ul className="flex flex-col gap-2">
          {list.map(n => <li key={n.id} className="rounded-lg bg-slate-50 p-3"><Tag>{audiences[n.audience]}</Tag> <b>{n.title}</b> <span className="text-sm text-slate-600">{fmtTime(n.created_at, event.timezone)}</span>{n.body && <p className="text-slate-700">{n.body}</p>}</li>)}
          {!list.length && <Empty>Nenhum aviso.</Empty>}
        </ul>
      )}</Loaded>
    </Card>
  )
}

/* ---------------------------------------------------------------- members & users */

type Member = { id: number; email: string; display_name: string; role: string; project_id: number | null }
const roles: Record<string, string> = { organizer: 'Organização', attendant: 'Atendimento', judge: 'Jurado', team: 'Equipe de projeto' }

export function MembersPanel({ event }: { event: EventInfo }) {
  const s = useLoad(() => get<Member[]>(`${base(event)}/members`), [event.id])
  const [f, setF] = useState({ email: '', role: 'attendant' })
  const a = useAction()
  return (
    <Card title="Equipe do evento">
      <Loaded s={s}>{list => (
        <Table head={['Pessoa', 'Papel', '']} caption="Membros do evento">
          {list.map(m => (
            <tr key={m.id}><td className={td}>{m.display_name}<br /><span className="text-slate-600">{m.email}</span></td><td className={td}>{roles[m.role]}</td>
              <td className={td}><ConfirmButton label="Remover" onConfirm={() => a.run(() => del(`${base(event)}/members/${m.id}`).then(() => s.reload()))} /></td></tr>
          ))}
        </Table>
      )}</Loaded>
      <form className="mt-3 grid gap-2 sm:grid-cols-3 sm:items-end" onSubmit={e => { e.preventDefault(); void a.run(() => post(`${base(event)}/members`, f).then(() => { setF({ ...f, email: '' }); void s.reload() }), 'Membro adicionado.') }}>
        <TextInput label="E-mail de usuário existente" type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} required />
        <SelectInput label="Papel" value={f.role} onChange={e => setF({ ...f, role: e.target.value })}>
          {Object.entries(roles).filter(([k]) => k !== 'team').map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </SelectInput>
        <Button type="submit">Adicionar</Button>
      </form>
      {a.view}
    </Card>
  )
}

type UserRow = { id: number; email: string; display_name: string; is_superadmin: boolean; is_active: boolean }

export function UsersPanel() {
  const s = useLoad(() => get<UserRow[]>('/users'), [])
  const [f, setF] = useState({ email: '', display_name: '', password: '' })
  const a = useAction()
  return (
    <Card title="Usuários da plataforma">
      <Loaded s={s}>{list => (
        <Table head={['Nome', 'E-mail', 'Situação', '']} caption="Usuários">
          {list.map(u => (
            <tr key={u.id}><td className={td}>{u.display_name}{u.is_superadmin && <Tag>superadmin</Tag>}</td><td className={td}>{u.email}</td>
              <td className={td}>{u.is_active ? <Tag tone="ok">ativo</Tag> : <Tag tone="error">desativado</Tag>}</td>
              <td className={td}><Button variant="ghost" onClick={() => a.run(() => patch(`/users/${u.id}`, { is_active: !u.is_active }).then(() => s.reload()))}>{u.is_active ? 'Desativar' : 'Reativar'}</Button></td></tr>
          ))}
        </Table>
      )}</Loaded>
      <form className="mt-3 grid gap-2 sm:grid-cols-2" onSubmit={e => { e.preventDefault(); void a.run(() => post('/users', f).then(() => { setF({ email: '', display_name: '', password: '' }); void s.reload() }), 'Usuário criado. Entregue a senha inicial por um canal seguro.') }}>
        <TextInput label="Nome" value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} required />
        <TextInput label="E-mail" type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} required />
        <TextInput label="Senha inicial" hint="Mínimo de 12 caracteres." type="password" autoComplete="new-password" minLength={12} value={f.password} onChange={e => setF({ ...f, password: e.target.value })} required />
        <div className="flex items-end"><Button type="submit">Criar usuário</Button></div>
      </form>
      {a.view}
    </Card>
  )
}
