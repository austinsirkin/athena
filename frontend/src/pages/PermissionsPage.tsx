/**
 * Admin-only: the 20 newest users, search by id, name fragment or role, and
 * Reader / Creator / Admin radios per user. Before every change the page
 * re-checks with the server that the current user is still an Admin; the
 * API enforces the same rule on the change itself.
 */
import { useState } from "react";
import { Link } from "react-router";

import { useApi } from "../api/ApiContext";
import { errorMessage } from "../api/errors";
import { ROLES, type Role, type User } from "../api/schemas";
import { useAuth, useCurrentUser } from "../auth/AuthContext";
import { isAdmin } from "../auth/roles";
import { Avatar } from "../components/Avatar";
import { SelectField, TextField } from "../components/Field";
import { EmptyState, ErrorState, Notice, Spinner } from "../components/Feedback";
import { ROLE_LABELS } from "../lib/format";
import { useAsync, useDebouncedValue } from "../lib/hooks";

function RoleRadios({
  user,
  shown,
  disabled,
  onChange,
}: {
  user: User;
  /** The role to show checked: the pending choice while saving, else the saved role. */
  shown: Role;
  disabled: boolean;
  onChange(role: Role): void;
}) {
  return (
    <fieldset className="role-radios" disabled={disabled}>
      <legend className="visually-hidden">Role for {user.name}</legend>
      {ROLES.map((role) => (
        <label key={role} className="role-radios__option">
          <input type="radio" name={`role-${user.id}`} value={role} checked={shown === role} onChange={() => onChange(role)} />
          {ROLE_LABELS[role]}
        </label>
      ))}
    </fieldset>
  );
}

export function PermissionsPage() {
  const api = useApi();
  const me = useCurrentUser();
  const { setUser, refresh } = useAuth();
  const [q, setQ] = useState("");
  const [roleFilter, setRoleFilter] = useState<Role | "">("");
  const debounced = useDebouncedValue(q.trim(), 150);
  const { state, reload, setData } = useAsync(
    () => (debounced || roleFilter ? api.searchUsers({ q: debounced || undefined, role: roleFilter || undefined }) : api.recentUsers()),
    [api, debounced, roleFilter],
  );
  const [pending, setPending] = useState<{ id: string; role: Role } | null>(null);
  const [message, setMessage] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  const changeRole = async (user: User, role: Role) => {
    if (pending || user.role === role) return;
    setPending({ id: user.id, role });
    setMessage(null);
    try {
      // Double-check the actor is still an Admin before changing anyone.
      const current = await api.me();
      setUser(current);
      if (!isAdmin(current.role)) {
        setMessage({ kind: "error", text: "Only Admins can change permissions. Your role has changed." });
        return;
      }
      const updated = await api.setRole(user.id, role);
      if (state.status === "success") {
        setData(state.data.map((u) => (u.id === updated.id ? updated : u)));
      }
      setMessage({ kind: "success", text: `${updated.name} is now ${ROLE_LABELS[updated.role]}.` });
      if (updated.id === me.id) await refresh();
    } catch (error) {
      setMessage({ kind: "error", text: errorMessage(error) });
    } finally {
      setPending(null);
    }
  };

  return (
    <section className="page">
      <header className="page__header">
        <div>
          <p className="eyebrow">Admin</p>
          <h1>Permissions</h1>
        </div>
      </header>
      <div className="card filters" role="search">
        <TextField label="Search users" hint="User id, email or part of a name" type="search" value={q} maxLength={200} onChange={(e) => setQ(e.target.value)} />
        <SelectField label="Permission level" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value as Role | "")}>
          <option value="">Any</option>
          {ROLES.map((r) => (
            <option key={r} value={r}>
              {ROLE_LABELS[r]}
            </option>
          ))}
        </SelectField>
      </div>
      {message && <Notice kind={message.kind}>{message.text}</Notice>}
      <div className="card">
        <h2>{debounced || roleFilter ? "Matching users" : "20 most recently created users"}</h2>
        {state.status === "loading" && <Spinner label="Loading users" />}
        {state.status === "error" && <ErrorState error={state.error} message={state.message} onRetry={reload} />}
        {state.status === "success" &&
          (state.data.length ? (
            <ul className="permissions">
              {state.data.map((u) => (
                <li key={u.id}>
                  <Avatar user={u} size={36} />
                  <div className="permissions__who">
                    <Link to={`/users/${u.id}`}>{u.name}</Link>
                    <span className="muted mono">{u.id}</span>
                  </div>
                  <RoleRadios
                    user={u}
                    shown={pending?.id === u.id ? pending.role : u.role}
                    disabled={pending !== null}
                    onChange={(role) => void changeRole(u, role)}
                  />
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState title="No matching users" />
          ))}
      </div>
    </section>
  );
}
