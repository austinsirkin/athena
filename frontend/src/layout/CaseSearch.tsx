/**
 * Live case search for the left nav. Each keystroke schedules a query
 * (debounced briefly so fast typing sends one request per pause rather than
 * one per character), the previous request is aborted, and answers that
 * arrive out of order are ignored.
 */
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router";

import { useApi } from "../api/ApiContext";
import { errorMessage } from "../api/errors";
import type { CaseSummary } from "../api/schemas";

export const SEARCH_DEBOUNCE_MS = 120;
export const SEARCH_MAX_LENGTH = 200;

type SearchState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "done"; results: CaseSummary[] }
  | { status: "error"; message: string };

export function CaseSearch() {
  const api = useApi();
  const navigate = useNavigate();
  const listId = useId();
  const [query, setQuery] = useState("");
  const [state, setState] = useState<SearchState>({ status: "idle" });
  const [active, setActive] = useState(-1);
  const requestSeq = useRef(0);

  useEffect(() => {
    const q = query.trim();
    if (!q) {
      setState({ status: "idle" });
      return;
    }
    const seq = ++requestSeq.current;
    const controller = new AbortController();
    setState({ status: "loading" });
    const timer = setTimeout(() => {
      api.searchCases({ q, limit: 10 }, controller.signal).then(
        (results) => {
          if (seq === requestSeq.current) {
            setState({ status: "done", results });
            setActive(-1);
          }
        },
        (error: unknown) => {
          if (controller.signal.aborted || seq !== requestSeq.current) return;
          setState({ status: "error", message: errorMessage(error) });
        },
      );
    }, SEARCH_DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [api, query]);

  const results = state.status === "done" ? state.results : [];

  const open = (c: CaseSummary) => {
    setQuery("");
    navigate(`/cases/${c.id}`);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown" && results.length) {
      event.preventDefault();
      setActive((i) => (i + 1) % results.length);
    } else if (event.key === "ArrowUp" && results.length) {
      event.preventDefault();
      setActive((i) => (i <= 0 ? results.length - 1 : i - 1));
    } else if (event.key === "Enter" && active >= 0 && results[active]) {
      event.preventDefault();
      open(results[active]);
    } else if (event.key === "Escape") {
      setQuery("");
    }
  };

  return (
    <div className="case-search" role="search">
      <label htmlFor={`${listId}-input`} className="case-search__label">
        Search cases
      </label>
      <input
        id={`${listId}-input`}
        className="input"
        type="search"
        placeholder="Case id, title or text…"
        autoComplete="off"
        spellCheck={false}
        maxLength={SEARCH_MAX_LENGTH}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={onKeyDown}
        role="combobox"
        aria-expanded={results.length > 0}
        aria-controls={`${listId}-list`}
        aria-autocomplete="list"
        aria-activedescendant={active >= 0 ? `${listId}-opt-${active}` : undefined}
      />
      <div className="case-search__status" aria-live="polite">
        {state.status === "loading" && <span className="muted">Searching…</span>}
        {state.status === "error" && <span className="field__error">{state.message}</span>}
        {state.status === "done" && results.length === 0 && <span className="muted">No matching cases.</span>}
      </div>
      {results.length > 0 && (
        <ul id={`${listId}-list`} className="case-search__results" role="listbox" aria-label="Matching cases">
          {results.map((c, i) => (
            <li
              key={c.id}
              id={`${listId}-opt-${i}`}
              role="option"
              aria-selected={i === active}
              className={i === active ? "is-active" : undefined}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => open(c)}
            >
              <span className="mono">{c.id}</span>
              <span className="case-search__title">{c.title}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
