import { useState, type ChangeEvent, type FormEvent } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router";

import { useApi } from "../api/ApiContext";
import type { AthenaApi, UserPatch } from "../api/client";
import { errorMessage, isApiError } from "../api/errors";
import type { Attributes, User } from "../api/schemas";
import { useAuth, useCurrentUser } from "../auth/AuthContext";
import { isAdmin } from "../auth/roles";
import { AttributeFields, AttributeList, validateAttributes } from "../components/AttributeFields";
import { Avatar } from "../components/Avatar";
import { TextArea, TextField } from "../components/Field";
import { EmptyState, ErrorState, Notice, Spinner } from "../components/Feedback";
import { TagList } from "../components/TagChip";
import { TagPicker } from "../components/TagPicker";
import { ROLE_LABELS, formatDateTime } from "../lib/format";
import { isNotFound, useAsync, useDebouncedValue } from "../lib/hooks";
import { NAME_MAX, validateEmail, validateName } from "../lib/validation";
import { CaseTable } from "./CaseTable";
import { NotFoundPage } from "./ErrorPages";

export const AVATAR_MAX_BYTES = 5 * 1024 * 1024;
export const AVATAR_TYPES = ["image/png", "image/jpeg", "image/webp"];

export function validateAvatarFile(file: File): string | undefined {
  if (!AVATAR_TYPES.includes(file.type)) return "Upload a PNG, JPEG or WebP image.";
  if (file.size > AVATAR_MAX_BYTES) return "Use an image under 5 MB.";
  if (file.size === 0) return "That file is empty.";
  return undefined;
}

export function ProfileRedirect() {
  const user = useCurrentUser();
  return <Navigate to={`/users/${user.id}`} replace />;
}

export function UsersPage() {
  const api = useApi();
  const [q, setQ] = useState("");
  const debounced = useDebouncedValue(q.trim(), 150);
  const { state, reload } = useAsync(() => (debounced ? api.searchUsers({ q: debounced }) : api.recentUsers()), [api, debounced]);
  return (
    <section className="page">
      <header className="page__header">
        <h1>People</h1>
      </header>
      <div className="card" role="search">
        <TextField label="Search people" hint="Name, email or user id" type="search" value={q} maxLength={200} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="card">
        {state.status === "loading" && <Spinner label="Loading people" />}
        {state.status === "error" && <ErrorState error={state.error} message={state.message} onRetry={reload} />}
        {state.status === "success" &&
          (state.data.length ? (
            <ul className="people">
              {state.data.map((u) => (
                <li key={u.id}>
                  <Avatar user={u} size={40} />
                  <div>
                    <Link to={`/users/${u.id}`}>{u.name}</Link>
                    <p className="muted">
                      {ROLE_LABELS[u.role]}
                      {!u.is_active && " · Deactivated"}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState title="No matching people" />
          ))}
      </div>
    </section>
  );
}

async function loadUserPage(api: AthenaApi, id: string) {
  const [user, cases, definitions] = await Promise.all([api.getUser(id), api.userCases(id), api.listAttributes("user")]);
  return { user, cases, definitions };
}

export function UserPage() {
  const api = useApi();
  const me = useCurrentUser();
  const { id = "" } = useParams();
  const { state, reload } = useAsync(() => loadUserPage(api, id), [api, id]);

  if (state.status === "loading") return <Spinner label="Loading profile" />;
  if (state.status === "error") {
    if (isNotFound(state.error)) return <NotFoundPage what="user" />;
    return <ErrorState error={state.error} message={state.message} onRetry={reload} />;
  }
  const { user, cases, definitions } = state.data;
  const canEdit = me.id === user.id || isAdmin(me.role);

  return (
    <article className="page">
      <header className="page__header profile-header">
        <Avatar user={user} size={96} />
        <div>
          <p className="eyebrow mono">{user.id}</p>
          <h1>{user.name}</h1>
          <p className="muted">
            {ROLE_LABELS[user.role]}
            {!user.is_active && " · Deactivated"}
            {user.email && ` · ${user.email}`}
          </p>
        </div>
        {canEdit && (
          <Link to={`/users/${user.id}/edit`} className="btn btn--primary">
            {me.id === user.id ? "Edit profile" : "Update user"}
          </Link>
        )}
      </header>
      <div className="grid">
        <div className="card">
          <h2>Bio</h2>
          {user.bio ? <p className="prewrap">{user.bio}</p> : <p className="muted">No bio yet.</p>}
          {isAdmin(me.role) && (
            <>
              <h2>Admin notes</h2>
              {user.notes ? <p className="prewrap">{user.notes}</p> : <p className="muted">No notes.</p>}
            </>
          )}
          <h2>Tags</h2>
          <TagList tags={user.tags} />
          {definitions.length > 0 && user.attributes && (
            <>
              <h2>Custom fields</h2>
              <AttributeList definitions={definitions} values={user.attributes} />
            </>
          )}
        </div>
        <aside className="card">
          <dl className="details">
            <div>
              <dt>Role</dt>
              <dd>{ROLE_LABELS[user.role]}</dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>{user.is_active ? "Active" : "Deactivated"}</dd>
            </div>
            <div>
              <dt>Joined</dt>
              <dd>{formatDateTime(user.date_joined)}</dd>
            </div>
          </dl>
        </aside>
      </div>
      <section className="card">
        <h2>Current cases</h2>
        {cases.length ? <CaseTable cases={cases} caption={`Cases assigned to ${user.name}`} /> : <EmptyState title="No cases assigned" />}
      </section>
    </article>
  );
}

async function loadUserEdit(api: AthenaApi, id: string) {
  const [user, definitions, tags, categories] = await Promise.all([
    api.getUser(id),
    api.listAttributes("user"),
    api.searchTags({ applies_to: "user" }),
    api.listCategories(),
  ]);
  return { user, definitions, tags, categories };
}

type UserForm = { name: string; email: string; bio: string; notes: string; is_active: boolean; tags: string[]; attributes: Attributes };

function AvatarEditor({ user, onChanged }: { user: User; onChanged(user: User): void }) {
  const api = useApi();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const problem = validateAvatarFile(file);
    setError(problem ?? null);
    if (problem) return;
    setBusy(true);
    try {
      onChanged(await api.uploadAvatar(user.id, file));
    } catch (e) {
      setError(isApiError(e) ? (e.fieldErrors.image?.[0] ?? errorMessage(e)) : errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.removeAvatar(user.id);
      onChanged({ ...user, has_avatar: false, avatar_version: null });
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="avatar-editor">
      <Avatar user={user} size={96} />
      <div>
        <label className="btn btn--secondary">
          {busy ? "Uploading…" : "Upload icon"}
          <input type="file" accept={AVATAR_TYPES.join(",")} className="visually-hidden" onChange={(e) => void upload(e)} disabled={busy} />
        </label>
        {user.has_avatar && (
          <button type="button" className="btn btn--link" onClick={() => void remove()} disabled={busy}>
            Remove icon
          </button>
        )}
        <p className="field__hint">PNG, JPEG or WebP up to 5 MB. Saved as a 256×256 image.</p>
        {error && (
          <p className="field__error" role="alert">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}

export function UserEditPage() {
  const api = useApi();
  const me = useCurrentUser();
  const { setUser: setCurrentUser } = useAuth();
  const navigate = useNavigate();
  const { id = "" } = useParams();
  const { state, reload, setData } = useAsync(() => loadUserEdit(api, id), [api, id]);
  const [form, setForm] = useState<UserForm | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const admin = isAdmin(me.role);

  if (state.status === "loading") return <Spinner label="Loading profile" />;
  if (state.status === "error") {
    if (isNotFound(state.error)) return <NotFoundPage what="user" />;
    return <ErrorState error={state.error} message={state.message} onRetry={reload} />;
  }
  const { user, definitions, tags, categories } = state.data;
  if (!admin && me.id !== user.id) return <Navigate to={`/users/${user.id}`} replace />;

  const values: UserForm = form ?? {
    name: user.name,
    email: user.email ?? "",
    bio: user.bio,
    notes: user.notes ?? "",
    is_active: user.is_active,
    tags: user.tags.map((t) => t.id),
    attributes: { ...(user.attributes ?? {}) },
  };
  const set = <K extends keyof UserForm>(key: K, value: UserForm[K]) => setForm({ ...values, [key]: value });

  const applyUser = (updated: User) => {
    setData({ ...state.data, user: updated });
    // Keep the top-nav avatar and name current when editing yourself.
    if (updated.id === me.id) setCurrentUser({ ...me, name: updated.name, bio: updated.bio, has_avatar: updated.has_avatar, avatar_version: updated.avatar_version });
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const clientErrors: Record<string, string> = {};
    const nameError = validateName(values.name);
    if (nameError) clientErrors.name = nameError;
    if (admin) {
      const emailError = validateEmail(values.email);
      if (emailError) clientErrors.email = emailError;
      Object.assign(clientErrors, validateAttributes(definitions, values.attributes));
    }
    setErrors(clientErrors);
    setFormError(null);
    if (Object.keys(clientErrors).length) return;
    // Non-admins may only send the fields they're allowed to change.
    const patch: UserPatch = admin
      ? { ...values, name: values.name.trim(), email: values.email.trim() }
      : { name: values.name.trim(), bio: values.bio };
    setBusy(true);
    try {
      const updated = await api.updateUser(user.id, patch);
      applyUser(updated);
      navigate(`/users/${user.id}`);
    } catch (error) {
      const fieldErrors: Record<string, string> = {};
      if (isApiError(error)) for (const [k, v] of Object.entries(error.fieldErrors)) if (v[0]) fieldErrors[k] = v[0];
      setErrors(fieldErrors);
      setFormError(errorMessage(error));
      setBusy(false);
    }
  };

  return (
    <section className="page page--form">
      <header className="page__header">
        <div>
          <p className="eyebrow">{me.id === user.id ? "Your profile" : "Update user"}</p>
          <h1>{user.name}</h1>
        </div>
      </header>
      <div className="card">
        <AvatarEditor user={user} onChanged={applyUser} />
      </div>
      <form onSubmit={submit} noValidate className="card form">
        {formError && <Notice kind="error" focusOnShow>{formError}</Notice>}
        <p className="muted">
          User id <span className="mono">{user.id}</span> is permanent and can't be changed.
        </p>
        <TextField label="Name" value={values.name} maxLength={NAME_MAX} onChange={(e) => set("name", e.target.value)} error={errors.name} required />
        {admin && (
          <TextField label="Email" type="email" value={values.email} maxLength={254} onChange={(e) => set("email", e.target.value)} error={errors.email} required />
        )}
        <TextArea label="Bio" value={values.bio} maxLength={2000} onChange={(e) => set("bio", e.target.value)} error={errors.bio} />
        {admin && (
          <>
            <TextArea label="Admin notes" hint="Only Admins can see these." value={values.notes} maxLength={5000} onChange={(e) => set("notes", e.target.value)} error={errors.notes} />
            <TagPicker entity="user" tags={tags} categories={categories} value={values.tags} onChange={(t) => set("tags", t)} isAdmin error={errors.tags} />
            <AttributeFields
              definitions={definitions}
              values={values.attributes}
              onChange={(key, value) => set("attributes", { ...values.attributes, [key]: value })}
              errors={errors}
            />
            {me.id !== user.id && (
              <label className="checkbox">
                <input type="checkbox" checked={values.is_active} onChange={(e) => set("is_active", e.target.checked)} />
                Account active
              </label>
            )}
          </>
        )}
        <div className="form__actions">
          <button type="submit" className="btn btn--primary" disabled={busy}>
            {busy ? "Saving…" : "Save changes"}
          </button>
          <Link to={`/users/${user.id}`} className="btn btn--secondary">
            Cancel
          </Link>
        </div>
      </form>
    </section>
  );
}
