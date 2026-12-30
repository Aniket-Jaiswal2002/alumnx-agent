import { lazy, StrictMode, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import ChatPage from './chat/ChatPage'
import './styles.css'

const DashboardPage = lazy(() => import('./dashboard/DashboardPage'))
const dashboard = location.pathname.replace(/\/$/, '') === '/dashboard'

createRoot(document.getElementById('root')!).render(
  <StrictMode>{dashboard ? <Suspense><DashboardPage /></Suspense> : <ChatPage />}</StrictMode>,
)
