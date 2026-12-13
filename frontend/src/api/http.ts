export function createJsonRequest(send: typeof fetch = (...args) => fetch(...args)) {
  return async function request<T>(path: string, method = 'GET', data?: unknown): Promise<T> {
    const response = await send(`/api${path}`, {
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      method,
      body: JSON.stringify(data),
    })
    if (!response.ok) {
      if (response.status === 401) window.dispatchEvent(new Event('auth:unauthorized'))
      const body = await response.json().catch(() => null)
      const detail = body?.detail
      throw new Error(
        typeof detail === 'string' && detail
          ? detail
          : `API error: ${response.status} ${response.statusText}`,
      )
    }
    return response.json()
  }
}
