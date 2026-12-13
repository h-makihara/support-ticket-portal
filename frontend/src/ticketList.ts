import type { PortalApi, Ticket } from "./api/contracts";

export const STATUS_OPTIONS = [
  { value: "", label: "すべて", names: [] },
  { value: "open", label: "対応待ち", names: ["対応待ち", "新規", "New"] },
  { value: "in_progress", label: "対応中", names: ["対応中", "In Progress"] },
  {
    value: "answered",
    label: "対応済",
    names: ["対応済", "回答済", "Resolved"],
  },
  {
    value: "pending_close",
    label: "クローズ待ち",
    names: ["クローズ待ち", "Rejected"],
  },
  { value: "closed", label: "クローズ", names: ["クローズ", "Closed"] },
];

const FETCH_PAGE_SIZE = 1000;

export async function fetchAllTickets(api: Pick<PortalApi, "getTickets">): Promise<Ticket[]> {
  const allTickets: Ticket[] = [];
  let offset = 0;
  let hasMore = true;

  while (hasMore) {
    const response = await api.getTickets({ limit: FETCH_PAGE_SIZE, offset });
    allTickets.push(...response.tickets);
    hasMore = response.pagination.has_more;
    offset += response.tickets.length;
    if (response.tickets.length === 0) break;
  }
  return allTickets;
}

export function filterTicketsByStatus(
  tickets: Ticket[],
  status: string,
): Ticket[] {
  const option = STATUS_OPTIONS.find((candidate) => candidate.value === status);
  if (!option || option.names.length === 0) return tickets;
  return tickets.filter((ticket) => option.names.includes(ticket.status));
}
