import type { PortalApi } from './contracts'
import { createJsonRequest } from './http'

export type * from './contracts'

export function createPortalApi(send?: typeof fetch): PortalApi {
  const sessionScope = Symbol()
  const request = createJsonRequest(sessionScope, send)
  return {
    sessionScope,
    getSession: () => request('/auth/session'),
    login: (username, password) => request('/auth/login', 'POST', { username, password }),
    logout: () => request('/auth/logout', 'POST'),

    getTickets(opts = {}) {
      const params = new URLSearchParams()
      if (opts.status) params.set('status', opts.status)
      if (opts.responderView) params.set('view', 'responder')
      if (opts.limit !== undefined) params.set('limit', String(opts.limit))
      if (opts.offset !== undefined) params.set('offset', String(opts.offset))

      const query = params.toString()
      return request(`/tickets${query ? `?${query}` : ''}`)
    },
    getTicket: id => request(`/tickets/${id}`),
    createTicket: data => request('/tickets', 'POST', data),
    async updateTicketCustomFields(id, data) {
      await request(`/tickets/${id}/custom-fields`, 'PATCH', data)
    },
    async addComment(id, body) {
      await request(`/tickets/${id}/comments`, 'POST', { body })
    },
    async answerTicket(id, body) {
      await request(`/tickets/${id}/answer`, 'POST', { body })
    },
    async updateStatus(id, statusId) {
      await request(`/tickets/${id}/status`, 'PATCH', { status_id: statusId })
    },
    async updatePriority(id, priorityId) {
      await request(`/tickets/${id}/priority`, 'PATCH', { priority_id: priorityId })
    },
    async claimTicket(id) {
      await request(`/tickets/${id}/assignee`, 'PATCH')
    },
    getTicketStatusOptions: () => request('/status/options'),
    getTicketPriorityOptions: () => request('/priority/options'),

    getFaqs(q = '', limit = 20, offset = 0) {
      const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
      if (q.trim()) params.set('q', q.trim())
      return request(`/faqs?${params}`)
    },
    getFaq: id => request(`/faqs/${encodeURIComponent(id)}`),
    createFaq: data => request('/faqs', 'POST', data),
    updateFaq: (id, data) => request(`/faqs/${encodeURIComponent(id)}`, 'PUT', data),
    deleteFaq: id => request(`/faqs/${encodeURIComponent(id)}`, 'DELETE'),
  }
}

export const defaultApi = createPortalApi()

// Keep the original named exports for consumers outside the React tree.
export const {
  getSession, login, logout,
  getTickets, getTicket, createTicket, updateTicketCustomFields,
  addComment, answerTicket, updateStatus, updatePriority, claimTicket,
  getTicketStatusOptions, getTicketPriorityOptions,
  getFaqs, getFaq, createFaq, updateFaq, deleteFaq,
} = defaultApi
