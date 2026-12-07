import { Link } from "react-router";

import type { CaseSummary } from "../api/schemas";
import { TagChip } from "../components/TagChip";
import { formatDateTime } from "../lib/format";

export function CaseTable({ cases, caption }: { cases: CaseSummary[]; caption: string }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="visually-hidden">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Case</th>
            <th scope="col">Title</th>
            <th scope="col">Project</th>
            <th scope="col">Assignee</th>
            <th scope="col">Tags</th>
            <th scope="col">Updated</th>
          </tr>
        </thead>
        <tbody>
          {cases.map((c) => (
            <tr key={c.id}>
              <td className="mono">
                <Link to={`/cases/${c.id}`}>{c.id}</Link>
              </td>
              <td>
                <Link to={`/cases/${c.id}`}>{c.title}</Link>
              </td>
              <td>{c.project ? <Link to={`/projects/${c.project.id}`}>{c.project.name}</Link> : <span className="muted">—</span>}</td>
              <td>{c.assignee ? <Link to={`/users/${c.assignee.id}`}>{c.assignee.name}</Link> : <span className="muted">Unassigned</span>}</td>
              <td>
                <span className="tag-row">
                  {c.tags.map((t) => (
                    <TagChip key={t.id} tag={t} />
                  ))}
                </span>
              </td>
              <td>
                <time dateTime={c.updated_at}>{formatDateTime(c.updated_at)}</time>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
