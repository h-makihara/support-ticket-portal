import type { Ticket, TicketCustomFields } from './api/contracts'
import type { RoleBearingUser } from './authz'

export function editableTicketFields(ticket: Ticket, user: RoleBearingUser): TicketCustomFields {
  const fields: TicketCustomFields = { customer_id: ticket.customer_id }
  if (!user.roles.includes('support')) return fields
  if (ticket.tracker === 'report') {
    fields.report_delivered = ticket.report_delivered
  }
  if (ticket.tracker === 'customer_visit') {
    fields.schedule_assigned = ticket.schedule_assigned
    if (ticket.visit_mode != null) fields.visit_mode = ticket.visit_mode
    fields.preferred_start_at_1 = ticket.preferred_start_at_1
    fields.preferred_start_at_2 = ticket.preferred_start_at_2
    fields.meeting_duration_minutes = ticket.meeting_duration_minutes
  }
  return fields
}
