import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../api/context";
import type { AuthUser, Ticket } from "../api/contracts";
import { priorityBadgeClass, priorityLabel } from "../priority";
import { groupTicketsByTracker } from "../ticketGrouping";
import { fetchAllTickets, filterTicketsByStatus, STATUS_OPTIONS } from "../ticketList";

const PAGE_SIZE = 20;

function TicketTable({ tickets }: { tickets: Ticket[] }) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th>ID</th>
          <th>件名</th>
          <th>顧客ID</th>
          <th>ステータス</th>
          <th>優先度</th>
          <th>作成日</th>
        </tr>
      </thead>
      <tbody>
        {tickets.map((ticket) => (
          <tr key={ticket.id}>
            <td>{ticket.id}</td>
            <td>
              <Link to={`/tickets/${ticket.id}`}>{ticket.subject}</Link>
            </td>
            <td>{ticket.customer_id || "-"}</td>
            <td>
              <span
                className={`status-badge status-${ticket.status.toLowerCase().replace(/\s+/g, "_")}`}
              >
                {ticket.status}
              </span>
            </td>
            <td>
              <span className={priorityBadgeClass(ticket)}>
                {priorityLabel(ticket)}
              </span>
            </td>
            <td>
              {ticket.created_on
                ? new Date(ticket.created_on).toLocaleDateString()
                : "-"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function TicketList({ user }: { user: AuthUser }) {
  const api = useApi();
  const [allTickets, setAllTickets] = useState<Ticket[]>([]);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const loadTickets = async (refresh = false) => {
    refresh ? setRefreshing(true) : setLoading(true);
    setError(null);
    try {
      setAllTickets(await fetchAllTickets(api));
      setOffset(0);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "チケットの取得に失敗しました");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    loadTickets();
  }, [api]);

  useEffect(() => {
    setOffset(0);
  }, [status]);

  const filteredTickets = useMemo(
    () => filterTicketsByStatus(allTickets, status),
    [allTickets, status],
  );
  const tickets = filteredTickets.slice(offset, offset + PAGE_SIZE);
  const ticketGroups = groupTicketsByTracker(tickets);
  const totalCount = filteredTickets.length;
  const totalPages = Math.ceil(totalCount / PAGE_SIZE);
  const currentPage = Math.floor(offset / PAGE_SIZE);

  const getPageNumbers = () => {
    const pages: number[] = [];
    const maxVisible = 5;
    let start = Math.max(0, currentPage - Math.floor(maxVisible / 2));
    const end = Math.min(totalPages, start + maxVisible);
    start = Math.max(0, end - maxVisible);
    for (let i = start; i < end; i++) pages.push(i);
    return pages;
  };

  if (loading) return <div className="loading">読み込み中...</div>;

  return (
    <div>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: "1rem",
        }}
      >
        <h1>チケット一覧</h1>
        <Link to="/create">
          <button className="btn btn-primary">+ 新規作成</button>
        </Link>
      </div>

      {error && (
        <div className="error">
          <strong>エラー:</strong> {error}
          <button
            className="btn btn-secondary"
            onClick={() => loadTickets()}
            style={{ marginLeft: "0.5rem" }}
          >
            再試行
          </button>
        </div>
      )}

      <div className="ticket-list-toolbar">
        <div className="ticket-status-filter">
          <label htmlFor="ticket-status-filter">ステータス</label>
          <select
            id="ticket-status-filter"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            aria-label="ステータスで絞り込み"
          >
            {STATUS_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>
        <span className="ticket-count">合計 {totalCount} 件</span>
        {user.roles.includes("support") && (
          <button
            className="btn btn-secondary refresh-button"
            onClick={() => loadTickets(true)}
            disabled={refreshing}
          >
            {refreshing ? "更新中…" : "↻ 更新"}
          </button>
        )}
      </div>

      {tickets.length === 0 ? (
        <div className="empty">チケットがありません</div>
      ) : (
        <>
          <div className="ticket-groups">
            {ticketGroups.map((group) => (
              <section
                aria-labelledby={`ticket-group-${group.tracker}`}
                className="ticket-group"
                key={group.tracker}
              >
                <h2 id={`ticket-group-${group.tracker}`}>{group.name}</h2>
                <TicketTable tickets={group.tickets} />
              </section>
            ))}
          </div>

          {totalPages > 1 && (
            <div className="pagination">
              <button
                className="btn btn-secondary"
                onClick={() => setOffset((currentPage - 1) * PAGE_SIZE)}
                disabled={currentPage === 0}
              >
                ← 前へ
              </button>
              {getPageNumbers().map((page) => (
                <button
                  key={page}
                  className={`btn ${page === currentPage ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => setOffset(page * PAGE_SIZE)}
                >
                  {page + 1}
                </button>
              ))}
              <button
                className="btn btn-secondary"
                onClick={() => setOffset((currentPage + 1) * PAGE_SIZE)}
                disabled={currentPage >= totalPages - 1}
              >
                次へ →
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
