// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { createPortalApi } from './client'

describe('portal HTTP client', () => {
  it('submits login as JSON with cookies through the selected fetch implementation', async () => {
    const session = {
      authenticated: true,
      user: { id: 1, username: 'support', name: 'サポート', roles: ['support'] },
    }
    const send = vi.fn<typeof fetch>().mockResolvedValue(Response.json(session))
    const api = createPortalApi(send)

    expect(await api.login('support', 'secret')).toEqual(session)
    expect(send).toHaveBeenCalledWith('/api/auth/login', expect.objectContaining({
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: 'support', password: 'secret' }),
    }))
  })

  it('dispatches auth:unauthorized only for 401 and preserves error details or a fallback', async () => {
    const send = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ detail: '権限がありません' }, { status: 403 }))
      .mockResolvedValueOnce(new Response('expired', { status: 401, statusText: 'Unauthorized' }))
    const api = createPortalApi(send)
    const expired = vi.fn()
    window.addEventListener('auth:unauthorized', expired)
    try {
      await expect(api.getSession()).rejects.toThrow('権限がありません')
      expect(expired).not.toHaveBeenCalled()
      await expect(api.getSession()).rejects.toThrow('API error: 401 Unauthorized')
      expect(expired).toHaveBeenCalledTimes(1)
    } finally {
      window.removeEventListener('auth:unauthorized', expired)
    }
  })

  it('sends responder filters and a zero offset and keeps requests local to each client', async () => {
    const page = { tickets: [], pagination: { limit: 20, offset: 0, total_count: 0, has_more: false } }
    const send = vi.fn<typeof fetch>().mockResolvedValue(Response.json(page))
    const api = createPortalApi(send)
    const other = createPortalApi(async () => Response.json({ detail: 'ok' }))

    await other.logout()
    expect(await api.getTickets({ status: 'in progress', responderView: true, limit: 20, offset: 0 })).toEqual(page)
    expect(send).toHaveBeenCalledTimes(1)
    expect(send).toHaveBeenCalledWith(
      '/api/tickets?status=in+progress&view=responder&limit=20&offset=0',
      expect.objectContaining({ credentials: 'include' }),
    )
  })

  it('encodes FAQ IDs and keeps the version on edits', async () => {
    const edit = { question: 'Q', answer: 'A', version: 3 }
    const send = vi.fn<typeof fetch>().mockResolvedValue(Response.json({ detail: '競合' }, { status: 409 }))
    const api = createPortalApi(send)

    await expect(api.updateFaq('a/b', edit)).rejects.toThrow('競合')
    expect(send).toHaveBeenCalledWith('/api/faqs/a%2Fb', expect.objectContaining({
      method: 'PUT', body: JSON.stringify(edit),
    }))
  })
})
