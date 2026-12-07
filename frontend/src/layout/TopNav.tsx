import { useEffect, useId, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { useApi } from "../api/ApiContext";
import type { Project } from "../api/schemas";
import { useAuth, useCurrentUser } from "../auth/AuthContext";
import { isAdmin } from "../auth/roles";
import { Avatar } from "../components/Avatar";
import { Logo } from "../components/Logo";
import { ROLE_LABELS } from "../lib/format";

function ProjectSelector() {
  const api = useApi();
  const navigate = useNavigate();
  const location = useLocation();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    api.searchProjects().then(
      (list) => active && setProjects(list),
      () => active && setFailed(true),
    );
    return () => {
      active = false;
    };
  }, [api]);

  const match = /^\/projects\/([A-Z0-9]+)/.exec(location.pathname);
  const current = match?.[1] ?? "";

  return (
    <div className="project-select">
      <label htmlFor="top-project" className="visually-hidden">
        Go to project
      </label>
      <select
        id="top-project"
        className="input input--dark"
        value={projects?.some((p) => p.id === current) ? current : ""}
        disabled={!projects}
        onChange={(e) => e.target.value && navigate(`/projects/${e.target.value}`)}
      >
        <option value="">{failed ? "Projects unavailable" : projects ? "Select a project" : "Loading projects…"}</option>
        {projects?.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </div>
  );
}

function ProfileMenu() {
  const user = useCurrentUser();
  const { logout } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const signOut = async () => {
    setOpen(false);
    await logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="profile-menu" ref={ref}>
      <button
        type="button"
        className="profile-menu__button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={`Account menu for ${user.name}`}
        onClick={() => setOpen((o) => !o)}
      >
        <Avatar user={user} size={36} />
      </button>
      {open && (
        <div id={menuId} className="profile-menu__list" role="menu">
          <div className="profile-menu__who">
            <strong>{user.name}</strong>
            <span className="muted">{ROLE_LABELS[user.role]}</span>
          </div>
          <Link role="menuitem" to="/profile" onClick={() => setOpen(false)}>
            Profile
          </Link>
          {isAdmin(user.role) && (
            <Link role="menuitem" to="/admin/permissions" onClick={() => setOpen(false)}>
              Permissions
            </Link>
          )}
          <button role="menuitem" type="button" onClick={() => void signOut()}>
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}

export function TopNav() {
  return (
    <header className="top-nav">
      <Logo />
      <ProjectSelector />
      <div className="top-nav__spacer" />
      <ProfileMenu />
    </header>
  );
}
