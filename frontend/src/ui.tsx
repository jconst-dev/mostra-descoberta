/** Small accessible component kit (buttons, fields, cards, messages, tabs, tables). */
import { useId, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react'

type Variant = 'primary' | 'secondary' | 'danger' | 'ghost'
const variants: Record<Variant, string> = {
  primary: 'bg-brand-700 text-white hover:bg-brand-800 disabled:bg-slate-400',
  secondary: 'bg-white text-brand-800 ring-1 ring-brand-600 hover:bg-brand-50 disabled:text-slate-400 disabled:ring-slate-300',
  danger: 'bg-danger-700 text-white hover:bg-red-900 disabled:bg-slate-400',
  ghost: 'text-brand-800 hover:bg-brand-50 disabled:text-slate-400',
}

export function Button({ variant = 'primary', busy, className = '', children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || busy}
      aria-busy={busy || undefined}
      className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 py-2 font-medium transition ${variants[variant]} ${className}`}
    >
      {busy && <span className="size-4 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />}
      {children}
    </button>
  )
}

export function Card({ title, children, actions, className = '' }: { title?: ReactNode; children: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <section className={`rounded-[var(--radius-card)] bg-white p-4 shadow-sm ring-1 ring-slate-200 sm:p-5 ${className}`}>
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="text-lg font-semibold text-slate-900">{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  )
}

export function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: (id: string, describedBy?: string) => ReactNode }) {
  const id = useId()
  const desc = hint || error ? `${id}-desc` : undefined
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium text-slate-800">{label}</label>
      {children(id, desc)}
      {(hint || error) && <p id={desc} className={`text-sm ${error ? 'text-danger-700' : 'text-slate-600'}`}>{error || hint}</p>}
    </div>
  )
}

const inputCls = 'min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 placeholder:text-slate-500 focus:border-brand-600'

export function TextInput({ label, hint, error, ...rest }: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string }) {
  return <Field label={label} hint={hint} error={error}>{(id, d) => <input id={id} aria-describedby={d} aria-invalid={!!error || undefined} className={inputCls} {...rest} />}</Field>
}

export function SelectInput({ label, hint, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & { label: string; hint?: string }) {
  return <Field label={label} hint={hint}>{(id, d) => <select id={id} aria-describedby={d} className={inputCls} {...rest}>{children}</select>}</Field>
}

type Tone = 'info' | 'ok' | 'warn' | 'error'
const tones: Record<Tone, string> = {
  info: 'bg-brand-50 text-brand-800 ring-brand-100',
  ok: 'bg-ok-50 text-ok-700 ring-green-200',
  warn: 'bg-warn-50 text-warn-700 ring-amber-200',
  error: 'bg-danger-50 text-danger-700 ring-red-200',
}

/** Message announced to screen readers (role=status / role=alert for errors). */
export function Message({ tone = 'info', children }: { tone?: Tone; children: ReactNode }) {
  if (!children) return null
  return <div role={tone === 'error' ? 'alert' : 'status'} className={`rounded-lg px-3 py-2 text-sm ring-1 ${tones[tone]}`}>{children}</div>
}

export function Tag({ tone = 'info', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${tones[tone]}`}>{children}</span>
}

export function Loading({ label = 'Carregando…' }: { label?: string }) {
  return <p role="status" className="py-6 text-center text-slate-600">{label}</p>
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-lg bg-slate-50 px-3 py-6 text-center text-slate-600">{children}</p>
}

export function Tabs<T extends string>({ tabs, value, onChange, label }: { tabs: [T, string][]; value: T; onChange: (t: T) => void; label: string }) {
  return (
    <nav aria-label={label} className="no-print -mx-1 flex gap-1 overflow-x-auto pb-1">
      {tabs.map(([k, t]) => (
        <button key={k} onClick={() => onChange(k)} aria-current={value === k ? 'page' : undefined}
          className={`min-h-11 shrink-0 rounded-lg px-3 py-2 text-sm font-medium ${value === k ? 'bg-brand-700 text-white' : 'text-brand-800 hover:bg-brand-50'}`}>
          {t}
        </button>
      ))}
    </nav>
  )
}

/** Destructive actions ask for confirmation inline (keyboard friendly, no window.confirm). */
export function ConfirmButton({ label, confirmLabel = 'Confirmar', onConfirm, variant = 'danger', busy }: { label: string; confirmLabel?: string; onConfirm: () => void; variant?: Variant; busy?: boolean }) {
  const [asking, setAsking] = useState(false)
  if (!asking) return <Button variant="secondary" onClick={() => setAsking(true)}>{label}</Button>
  return (
    <span className="inline-flex gap-2" role="group" aria-label={`Confirmar: ${label}`}>
      <Button variant={variant} busy={busy} autoFocus onClick={() => { setAsking(false); onConfirm() }}>{confirmLabel}</Button>
      <Button variant="ghost" onClick={() => setAsking(false)}>Cancelar</Button>
    </span>
  )
}

export function Table({ head, children, caption }: { head: ReactNode[]; children: ReactNode; caption?: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[32rem] text-left text-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead className="border-b border-slate-200 text-slate-700"><tr>{head.map((h, i) => <th key={i} scope="col" className="px-2 py-2 font-semibold">{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-slate-100">{children}</tbody>
      </table>
    </div>
  )
}

export function Page({ children, header }: { children: ReactNode; header?: ReactNode }) {
  return (
    <div className="min-h-dvh">
      <a href="#conteudo" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:p-2">Pular para o conteúdo</a>
      {header}
      <main id="conteudo" className="mx-auto flex max-w-5xl flex-col gap-4 px-3 py-4 sm:px-5">{children}</main>
    </div>
  )
}
