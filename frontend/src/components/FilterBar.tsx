import { useEffect, useState } from "react";
import { EMPTY_FILTERS, type Filters, hasActiveFilters, type SourceFilter } from "../lib/urlState";
import type { MeetingStatus } from "../api/types";

const SEARCH_DEBOUNCE_MS = 250;

interface Props {
  filters: Filters;
  onChange: (filters: Filters) => void;
  total: number | undefined;
}

/** Filters are applied by the API; this only edits them. The search box waits for a pause in typing. */
export function FilterBar({ filters, onChange, total }: Props) {
  const [search, setSearch] = useState(filters.q);

  // Follow outside changes to q (Clear filters, picking an id in the sync report).
  useEffect(() => setSearch(filters.q), [filters.q]);

  useEffect(() => {
    if (search === filters.q) return;
    const timer = setTimeout(() => onChange({ ...filters, q: search }), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [search, filters, onChange]);

  return (
    <form className="filter-bar" role="search" onSubmit={(event) => event.preventDefault()}>
      <label>
        Source
        <select
          value={filters.source}
          onChange={(e) => onChange({ ...filters, source: e.target.value as SourceFilter | "" })}
        >
          <option value="">All</option>
          <option value="both">Both (matched)</option>
          <option value="crm">CRM only</option>
          <option value="calendar">Calendar only</option>
        </select>
      </label>
      <label>
        Status
        <select
          value={filters.status}
          onChange={(e) => onChange({ ...filters, status: e.target.value as MeetingStatus | "" })}
        >
          <option value="">All</option>
          <option value="confirmed">Confirmed</option>
          <option value="tentative">Tentative</option>
          <option value="cancelled">Cancelled</option>
        </select>
      </label>
      <label className="checkbox">
        <input
          type="checkbox"
          checked={filters.conflictsOnly}
          onChange={(e) => onChange({ ...filters, conflictsOnly: e.target.checked })}
        />
        Conflicts only
      </label>
      <label className="checkbox">
        <input
          type="checkbox"
          checked={filters.issuesOnly}
          onChange={(e) => onChange({ ...filters, issuesOnly: e.target.checked })}
        />
        Issues only
      </label>
      <label className="search">
        Search
        <input
          type="search"
          value={search}
          maxLength={200}
          placeholder="Title, client, attendee, record id…"
          onChange={(e) => setSearch(e.target.value)}
        />
      </label>
      <button type="button" onClick={() => onChange(EMPTY_FILTERS)} disabled={!hasActiveFilters(filters)}>
        Clear filters
      </button>
      <p className="result-count" aria-live="polite">
        {total === undefined ? "" : `${total} ${total === 1 ? "meeting" : "meetings"}`}
      </p>
    </form>
  );
}
