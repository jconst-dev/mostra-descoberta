import { StrictMode, lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import { VisitorApp } from './visitor/VisitorApp'
import { TeamPage } from './team/TeamPage'
import { Loading } from './ui'

const AdminApp = lazy(() => import('./admin/AdminApp').then(m => ({ default: m.AdminApp })))

function Root() {
  const path = window.location.pathname
  if (path.startsWith('/admin')) return <Suspense fallback={<Loading />}><AdminApp /></Suspense>
  if (path.startsWith('/equipe')) return <TeamPage />
  return <VisitorApp />
}

createRoot(document.getElementById('root')!).render(<StrictMode><Root /></StrictMode>)

// Offline shell only: the service worker never caches /api responses.
if ('serviceWorker' in navigator && import.meta.env.PROD) {
  window.addEventListener('load', () => { void navigator.serviceWorker.register('/sw.js') })
}
