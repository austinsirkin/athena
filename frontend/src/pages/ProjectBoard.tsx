/**
 * The project board: the project's cases as cards in one swim lane per step
 * of the project's review workflow. Creators and Admins move a card by
 * dragging it to another lane or with the card's "Move to" menu (keyboard
 * and screen-reader friendly); either way the API applies the step, checks
 * permissions, records history and refuses stale moves.
 */
import { useState, type DragEvent } from "react";
import { Link } from "react-router";

import { useApi } from "../api/ApiContext";
import { errorMessage, isApiError } from "../api/errors";
import type { Board, BoardColumn, CaseSummary } from "../api/schemas";
import { Avatar } from "../components/Avatar";
import { ErrorState, Notice, Spinner } from "../components/Feedback";
import { TagChip } from "../components/TagChip";
import { useAsync } from "../lib/hooks";

export const NO_STEP_LABEL = "No step yet";
const DRAG_TYPE = "application/x-athena-case";

export const columnKey = (column: BoardColumn) => column.step?.id ?? "none";
const columnName = (column: BoardColumn) => column.step?.name ?? NO_STEP_LABEL;

/** Where a card is now: the column index and the card. */
export function findCard(board: Board, caseId: string): { from: number; card: CaseSummary } | null {
  for (const [from, column] of board.columns.entries()) {
    const card = column.cases.find((c) => c.id === caseId);
    if (card) return { from, card };
  }
  return null;
}

/** The board with `caseId` moved to the top of the column for `stepId`. */
export function withCardMoved(board: Board, caseId: string, stepId: string, updated?: CaseSummary): Board {
  const found = findCard(board, caseId);
  if (!found) return board;
  const card = updated ?? found.card;
  return {
    ...board,
    columns: board.columns.map((column) => {
      const without = column.cases.filter((c) => c.id !== caseId);
      const leaving = without.length !== column.cases.length;
      if (column.step?.id === stepId) return { ...column, cases: [card, ...without], total: column.total + (leaving ? 0 : 1) };
      return leaving ? { ...column, cases: without, total: column.total - 1 } : column;
    })
    // Like the API, the "no step" lane only shows while it holds cases.
    .filter((column) => column.step !== null || column.total > 0),
  };
}

function CaseCard({
  card,
  column,
  board,
  canMove,
  busy,
  onMove,
  onDragStart,
}: {
  card: CaseSummary;
  column: BoardColumn;
  board: Board;
  canMove: boolean;
  busy: boolean;
  onMove(stepId: string): void;
  onDragStart(event: DragEvent<HTMLLIElement>): void;
}) {
  const workflowId = board.workflow.id;
  const otherTags = card.tags.filter((t) => t.category?.id !== workflowId);
  const targets = board.columns.filter((c) => c.step && c.step.is_active && c.step.id !== column.step?.id);
  return (
    <li
      className={busy ? "board-card is-busy" : "board-card"}
      draggable={canMove && !busy}
      onDragStart={onDragStart}
      aria-busy={busy || undefined}
      data-case-id={card.id}
    >
      <Link to={`/cases/${card.id}`} className="board-card__title">
        {card.title}
      </Link>
      <div className="board-card__meta">
        <span className="mono muted">{card.id}</span>
        {card.assignee ? (
          <span className="board-card__assignee" title={`Assigned to ${card.assignee.name}`}>
            <Avatar user={card.assignee} size={20} />
            {card.assignee.name}
          </span>
        ) : (
          <span className="muted">Unassigned</span>
        )}
      </div>
      {otherTags.length > 0 && (
        <span className="tag-row">
          {otherTags.map((t) => (
            <TagChip key={t.id} tag={t} />
          ))}
        </span>
      )}
      {canMove && targets.length > 0 && (
        <label className="board-card__move">
          <span className="visually-hidden">Move {card.title} to</span>
          <select className="input input--small" value="" disabled={busy} onChange={(e) => e.target.value && onMove(e.target.value)}>
            <option value="">Move to…</option>
            {targets.map((c) => (
              <option key={c.step!.id} value={c.step!.id}>
                {c.step!.name}
              </option>
            ))}
          </select>
        </label>
      )}
    </li>
  );
}

function Lane({
  column,
  board,
  canMove,
  pending,
  dropTarget,
  onMove,
  onDragStartCard,
  onDragOver,
  onDragLeave,
  onDrop,
}: {
  column: BoardColumn;
  board: Board;
  canMove: boolean;
  pending: string | null;
  dropTarget: boolean;
  onMove(caseId: string, stepId: string): void;
  onDragStartCard(event: DragEvent<HTMLLIElement>, caseId: string): void;
  onDragOver(event: DragEvent<HTMLElement>): void;
  onDragLeave(): void;
  onDrop(event: DragEvent<HTMLElement>): void;
}) {
  const accepts = canMove && column.step !== null && column.step.is_active;
  const headingId = `lane-${columnKey(column)}`;
  const hidden = column.total - column.cases.length;
  const classes = ["board-lane", dropTarget ? "is-drop-target" : "", column.step && !column.step.is_active ? "is-retired" : ""].filter(Boolean).join(" ");
  return (
    <section
      className={classes}
      aria-labelledby={headingId}
      data-step={column.step?.id ?? ""}
      onDragOver={accepts ? onDragOver : undefined}
      onDragLeave={accepts ? onDragLeave : undefined}
      onDrop={accepts ? onDrop : undefined}
    >
      <header className="board-lane__header">
        {column.step && <span className="board-lane__dot" style={{ background: column.step.color }} aria-hidden="true" />}
        <h3 id={headingId}>{columnName(column)}</h3>
        <span className="badge badge--muted" aria-label={`${column.total} ${column.total === 1 ? "case" : "cases"}`}>
          {column.total}
        </span>
      </header>
      {column.step && !column.step.is_active && <p className="muted small">Retired step</p>}
      <ul className="board-lane__cards">
        {column.cases.map((card) => (
          <CaseCard
            key={card.id}
            card={card}
            column={column}
            board={board}
            canMove={canMove}
            busy={pending === card.id}
            onMove={(stepId) => onMove(card.id, stepId)}
            onDragStart={(e) => onDragStartCard(e, card.id)}
          />
        ))}
      </ul>
      {column.cases.length === 0 && <p className="board-lane__empty muted">{accepts ? "Drop a case here" : "No cases"}</p>}
      {hidden > 0 && <p className="muted small">And {hidden} more. Search the cases page to see them all.</p>}
    </section>
  );
}

export function ProjectBoard({ projectId, canMove, refreshKey = 0 }: { projectId: string; canMove: boolean; refreshKey?: number }) {
  const api = useApi();
  const { state, reload, setData } = useAsync(() => api.getBoard(projectId), [api, projectId, refreshKey]);
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  if (state.status === "loading") return <Spinner label="Loading board" />;
  if (state.status === "error") return <ErrorState error={state.error} message={state.message} onRetry={reload} />;
  const board = state.data;

  const move = async (caseId: string, stepId: string) => {
    const found = findCard(board, caseId);
    const target = board.columns.find((c) => c.step?.id === stepId);
    if (!found || !target || pending || board.columns[found.from]?.step?.id === stepId) return;
    setNotice(null);
    setPending(caseId);
    setData(withCardMoved(board, caseId, stepId));
    try {
      const saved = await api.moveCase(caseId, stepId, found.card.version);
      const updated: CaseSummary = { ...found.card, version: saved.version, tags: saved.tags, updated_at: saved.updated_at };
      setData(withCardMoved(board, caseId, stepId, updated));
      setNotice({ kind: "success", text: `Moved "${found.card.title}" to ${target.step!.name}.` });
    } catch (error) {
      setData(board);
      const stale = isApiError(error) && error.code === "stale_version";
      setNotice({
        kind: "error",
        text: stale ? `"${found.card.title}" was changed by someone else, so it was not moved. The board has been refreshed.` : errorMessage(error),
      });
      if (stale) reload();
    } finally {
      setPending(null);
    }
  };

  const onDragStartCard = (event: DragEvent<HTMLLIElement>, caseId: string) => {
    setDragging(caseId);
    event.dataTransfer?.setData(DRAG_TYPE, caseId);
    event.dataTransfer?.setData("text/plain", caseId);
    if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
  };

  const droppedId = (event: DragEvent<HTMLElement>) => event.dataTransfer?.getData(DRAG_TYPE) || dragging;

  return (
    <div className="board" onDragEnd={() => (setDragging(null), setOver(null))}>
      <p className="muted small">
        Workflow: <strong>{board.workflow.name}</strong>
        {canMove ? ". Drag a case to another step, or use its Move to menu." : "."}
      </p>
      <div aria-live="polite">{notice && <Notice kind={notice.kind}>{notice.text}</Notice>}</div>
      <div className="board__lanes">
        {board.columns.map((column) => (
          <Lane
            key={columnKey(column)}
            column={column}
            board={board}
            canMove={canMove}
            pending={pending}
            dropTarget={over === columnKey(column)}
            onMove={(caseId, stepId) => void move(caseId, stepId)}
            onDragStartCard={onDragStartCard}
            onDragOver={(event) => {
              event.preventDefault();
              if (event.dataTransfer) event.dataTransfer.dropEffect = "move";
              setOver(columnKey(column));
            }}
            onDragLeave={() => setOver(null)}
            onDrop={(event) => {
              event.preventDefault();
              const caseId = droppedId(event);
              setDragging(null);
              setOver(null);
              if (caseId && column.step) void move(caseId, column.step.id);
            }}
          />
        ))}
      </div>
    </div>
  );
}
