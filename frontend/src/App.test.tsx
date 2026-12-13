// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import App from './App'
import { createPortalApi, defaultApi } from './api/client'
import type { AuthSession, PortalApi } from './api/contracts'
import { ApiProvider } from './api/context'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('uses the supplied session and FAQ services and returns to login when the session expires', async () => {
  const api: PortalApi = {
    ...defaultApi,
    getSession: async () => ({
      authenticated: true,
      user: { id: 1, username: 'user', name: '営業担当', roles: ['sales'] },
    }),
    getFaqs: async () => ({
      faqs: [{
        id: '1', question: '社内の質問', answer: '回答', version: 1, author: '担当者',
        created_on: '2026-01-01', updated_on: '2026-01-01',
      }],
      pagination: { offset: 0, limit: 20, total_count: 1, has_more: false },
    }),
  }
  render(
    <ApiProvider value={api}>
      <MemoryRouter initialEntries={['/faqs']}>
        <App />
      </MemoryRouter>
    </ApiProvider>,
  )

  expect(await screen.findByRole('link', { name: '社内の質問' })).toBeVisible()
  expect(screen.getByText('営業担当')).toBeVisible()
  act(() => { window.dispatchEvent(new Event('auth:unauthorized')) })
  expect(screen.getByRole('button', { name: 'ログイン' })).toBeVisible()
})

it('defaults to the browser session endpoint without a provider', async () => {
  const send = vi.fn<typeof fetch>().mockResolvedValue(Response.json({ detail: 'expired' }, { status: 401 }))
  vi.stubGlobal('fetch', send)

  render(<MemoryRouter><App /></MemoryRouter>)

  expect(await screen.findByRole('button', { name: 'ログイン' })).toBeVisible()
  expect(send).toHaveBeenCalledWith('/api/auth/session', expect.objectContaining({ credentials: 'include' }))
})

function withApi(api: PortalApi) {
  return (
    <ApiProvider value={api}>
      <MemoryRouter initialEntries={['/faqs/new']}>
        <App />
      </MemoryRouter>
    </ApiProvider>
  )
}

const first: AuthSession = {
  authenticated: true,
  user: { id: 1, username: 'first', name: '旧担当', roles: ['support'] },
}
const second: AuthSession = {
  authenticated: true,
  user: { id: 2, username: 'second', name: '新担当', roles: ['support'] },
}

it('hides the previous user and protected page while checking the new provider', async () => {
  const { rerender } = render(withApi({ ...defaultApi, getSession: async () => first }))
  expect(await screen.findByText('旧担当')).toBeVisible()
  expect(screen.getByRole('heading', { name: 'FAQを作成' })).toBeVisible()

  rerender(withApi({ ...defaultApi, getSession: () => new Promise(() => {}) }))

  expect(screen.queryByText('旧担当')).not.toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'FAQを作成' })).not.toBeInTheDocument()
  expect(screen.getByText('ログイン状態を確認しています…')).toBeVisible()
})

it('ignores a late session result from a replaced provider', async () => {
  let finish!: (session: AuthSession) => void
  const pending = new Promise<AuthSession>(resolve => { finish = resolve })
  const { rerender } = render(withApi({ ...defaultApi, getSession: () => pending }))

  rerender(withApi({ ...defaultApi, getSession: async () => second }))
  expect(await screen.findByText('新担当')).toBeVisible()
  await act(async () => { finish(first) })

  expect(screen.queryByText('旧担当')).not.toBeInTheDocument()
  expect(screen.getByText('新担当')).toBeVisible()
})

it('does not sign out the current user on a late 401 from a previous client', async () => {
  let finish!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { finish = resolve })
  const previous = createPortalApi(() => pending)
  const current = createPortalApi(vi.fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json(second))
    .mockResolvedValueOnce(Response.json({ detail: 'expired' }, { status: 401 })))
  const { rerender } = render(withApi(previous))

  rerender(withApi(current))
  expect(await screen.findByText('新担当')).toBeVisible()
  await act(async () => { finish(Response.json({ detail: 'expired' }, { status: 401 })) })

  expect(screen.getByText('新担当')).toBeVisible()

  await act(async () => { await expect(current.getSession()).rejects.toThrow('expired') })
  expect(screen.getByRole('button', { name: 'ログイン' })).toBeVisible()
})
