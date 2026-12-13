export interface AuthUser {
  id: number
  username: string
  name: string
  roles: string[]
}

export interface AuthSession {
  authenticated: true
  user: AuthUser
}

export interface Ticket {
  id: number
  subject: string
  description: string
  status: string
  priority: number
  priority_name: string
  tracker: TrackerKey
  tracker_name: string
  assignee: {
    id: number
    name: string
  } | null
  latest_support_responder?: {
    id: number
    name: string
  } | null
  created_on?: string
  updated_on?: string
  notes?: Array<{ body: string; author: string; created_on: string }>
  audit_log?: AuditEntry[]
  customer_id: string
  report_delivered?: boolean
  schedule_assigned?: boolean
  visit_mode?: VisitMode | null
  preferred_start_at_1?: string | null
  preferred_start_at_2?: string | null
  meeting_duration_minutes?: number | null
}

export type TrackerKey = 'inquiry' | 'report' | 'customer_visit'
export type VisitMode = 'オンライン' | 'オフライン'

export interface PaginationInfo {
  limit: number
  offset: number
  total_count: number
  has_more: boolean
}

export interface TicketListResponse {
  tickets: Ticket[]
  pagination: PaginationInfo
}

export interface GetTicketsOptions {
  status?: string
  responderView?: boolean
  limit?: number
  offset?: number
}

export interface TicketCustomFields {
  customer_id: string
  report_delivered?: boolean
  schedule_assigned?: boolean
  visit_mode?: VisitMode
  preferred_start_at_1?: string | null
  preferred_start_at_2?: string | null
  meeting_duration_minutes?: number | null
}

export interface TicketStatusOption {
  id: number
  label: string
}

export interface TicketPriorityOption {
  id: number
  label: string
  is_default: boolean
}

export interface Faq {
  id: string
  question: string
  answer: string
  version: number
  author: string
  created_on: string
  updated_on: string
}

export interface FaqListResponse {
  faqs: Faq[]
  pagination: PaginationInfo
}

// ── Audit Log Types ────────────────────────────────────────────────

export interface AuditChange {
  field: string
  display_field: string
  old_value?: string | null
  new_value?: string | null
}

export interface AuditEntry {
  type: 'comment' | 'change' | 'both'
  author: string
  created_on: string
  comment?: string
  changes: AuditChange[]
}

export interface NewTicket extends TicketCustomFields {
  tracker: TrackerKey
  subject: string
  description: string
  priority?: number
}

export interface PortalApi {
  /** Identifies this client's auth:unauthorized events without exposing credentials. */
  readonly sessionScope?: symbol
  getSession(): Promise<AuthSession>
  login(username: string, password: string): Promise<AuthSession>
  logout(): Promise<{ detail: string }>

  getTickets(options?: GetTicketsOptions): Promise<TicketListResponse>
  getTicket(id: number): Promise<Ticket>
  createTicket(data: NewTicket): Promise<Ticket>
  updateTicketCustomFields(id: number, data: Partial<TicketCustomFields>): Promise<void>
  addComment(id: number, body: string): Promise<void>
  answerTicket(id: number, body: string): Promise<void>
  updateStatus(id: number, statusId: number): Promise<void>
  updatePriority(id: number, priorityId: number): Promise<void>
  claimTicket(id: number): Promise<void>
  getTicketStatusOptions(): Promise<TicketStatusOption[]>
  getTicketPriorityOptions(): Promise<TicketPriorityOption[]>

  getFaqs(q?: string, limit?: number, offset?: number): Promise<FaqListResponse>
  getFaq(id: string): Promise<Faq>
  createFaq(data: Pick<Faq, 'question' | 'answer'>): Promise<Faq>
  updateFaq(id: string, data: Pick<Faq, 'question' | 'answer' | 'version'>): Promise<Faq>
  deleteFaq(id: string): Promise<{ detail: string }>
}
