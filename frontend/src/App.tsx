import { useEffect, useState } from 'react'
import { Routes, Route } from 'react-router-dom'
import { Navbar } from './components/Navbar'
import { TicketList } from './pages/TicketList'
import { TicketDetail } from './pages/TicketDetail'
import { TicketCreate } from './pages/TicketCreate'
import { AnswerTicketList } from './pages/AnswerTicketList'
import { Login } from './pages/Login'
import { FaqList } from './pages/FaqList'
import { FaqDetail } from './pages/FaqDetail'
import { FaqForm } from './pages/FaqForm'
import { useApi } from './api/context'
import type { AuthUser, PortalApi } from './api/contracts'
import { RequireCapability } from './components/RequireCapability'

function App() {
  const api = useApi()
  const [session, setSession] = useState<{ api: PortalApi, user?: AuthUser | null }>({ api })

  function setUser(user: AuthUser | null) {
    setSession(current => current.api === api ? { api, user } : current)
  }

  useEffect(() => {
    let active = true
    setSession({ api })
    const expired = (event: Event) => {
      const scope = event instanceof CustomEvent ? event.detail?.sessionScope : undefined
      if (scope === undefined || scope === api.sessionScope) setUser(null)
    }
    window.addEventListener('auth:unauthorized', expired)
    api.getSession().then(
      result => { if (active) setUser(result.user) },
      () => { if (active) setUser(null) },
    )
    return () => {
      active = false
      window.removeEventListener('auth:unauthorized', expired)
    }
  }, [api])

  async function handleLogout() {
    try { await api.logout() } finally { setUser(null) }
  }

  const user = session.api === api ? session.user : undefined
  if (user === undefined) return <div className="loading auth-loading">ログイン状態を確認しています…</div>
  if (!user) return <Login onLogin={setUser} />

  return (
    <div className="app">
      <Navbar user={user} onLogout={handleLogout} />
      <main className="container">
        <Routes>
          <Route path="/" element={
            <RequireCapability user={user} capability="tickets:list">
              <TicketList user={user} />
            </RequireCapability>
          } />
          <Route path="/create" element={
            <RequireCapability user={user} capability="tickets:create" redirectTo="/">
              <TicketCreate user={user} />
            </RequireCapability>
          } />
          <Route path="/tickets/:id" element={<TicketDetail user={user} />} />
          <Route path="/answer" element={
            <RequireCapability user={user} capability="tickets:answer" redirectTo="/">
              <AnswerTicketList />
            </RequireCapability>
          } />
          <Route path="/faqs" element={
            <RequireCapability user={user} capability="faqs:read" redirectTo="/">
              <FaqList user={user} />
            </RequireCapability>
          } />
          <Route path="/faqs/new" element={
            <RequireCapability user={user} capability="faqs:write" redirectTo="/faqs">
              <FaqForm />
            </RequireCapability>
          } />
          <Route path="/faqs/:id" element={
            <RequireCapability user={user} capability="faqs:read" redirectTo="/">
              <FaqDetail user={user} />
            </RequireCapability>
          } />
          <Route path="/faqs/:id/edit" element={
            <RequireCapability user={user} capability="faqs:write" redirectTo="/faqs">
              <FaqForm />
            </RequireCapability>
          } />
        </Routes>
      </main>
    </div>
  )
}

export default App
