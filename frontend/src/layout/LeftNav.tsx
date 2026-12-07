import { Link, NavLink } from "react-router";

import { canCreateCases, isAdmin } from "../auth/roles";
import { useCurrentUser } from "../auth/AuthContext";
import { CaseSearch } from "./CaseSearch";

export function LeftNav() {
  const user = useCurrentUser();
  return (
    <nav className="left-nav" aria-label="Main">
      {canCreateCases(user.role) && (
        <Link to="/cases/new" className="btn btn--primary btn--block">
          + Create case
        </Link>
      )}
      <CaseSearch />
      <ul className="left-nav__links">
        <li>
          <NavLink to="/" end>
            Dashboard
          </NavLink>
        </li>
        <li>
          <NavLink to="/cases">All cases</NavLink>
        </li>
        <li>
          <NavLink to="/projects">Projects</NavLink>
        </li>
        <li>
          <NavLink to="/users">People</NavLink>
        </li>
      </ul>
      {isAdmin(user.role) && (
        <>
          <p className="left-nav__heading">Admin</p>
          <ul className="left-nav__links">
            <li>
              <NavLink to="/admin/permissions">Permissions</NavLink>
            </li>
            <li>
              <NavLink to="/admin/tags">Tags &amp; review steps</NavLink>
            </li>
            <li>
              <NavLink to="/admin/fields">Custom fields</NavLink>
            </li>
          </ul>
        </>
      )}
    </nav>
  );
}
