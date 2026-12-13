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
import type { AuthUser } from './api/contracts'
import { RequireCapability } from './components/RequireCapability'

function App() {
  const api = useApi()
  const [user, setUser] = useState<AuthUser | null>(null)
  const [checking, setChecking] = useState(true)

  useEffect(() => {
    api.getSession().then(session => setUser(session.user)).catch(() => setUser(null)).finally(() => setChecking(false))
    const expired = () => setUser(null)
    window.addEventListener('auth:unauthorized', expired)
    return () => window.removeEventListener('auth:unauthorized', expired)
  }, [api])

  async function handleLogout() {
    try { await api.logout() } finally { setUser(null) }
  }

  if (checking) return <div className="loading auth-loading">ログイン状態を確認しています…</div>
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
