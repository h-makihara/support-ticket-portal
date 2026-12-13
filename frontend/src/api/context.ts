import { createContext, useContext } from 'react'
import { defaultApi } from './client'
import type { PortalApi } from './contracts'

const ApiContext = createContext<PortalApi>(defaultApi)

export const ApiProvider = ApiContext.Provider

export function useApi(): PortalApi {
  return useContext(ApiContext)
}
