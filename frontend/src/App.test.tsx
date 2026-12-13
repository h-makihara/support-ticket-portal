// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import App from './App'
import { defaultApi } from './api/client'
import type { PortalApi } from './api/contracts'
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
