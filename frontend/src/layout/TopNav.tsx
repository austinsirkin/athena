import { useEffect, useId, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";

import { useAuth, useCurrentUser } from "../auth/AuthContext";
import { isAdmin } from "../auth/roles";
import { Avatar } from "../components/Avatar";
import { Logo } from "../components/Logo";
import { ROLE_LABELS } from "../lib/format";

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
      <div className="top-nav__spacer" />
      <ProfileMenu />
    </header>
  );
}
