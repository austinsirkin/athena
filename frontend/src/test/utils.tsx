import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";

import { ApiProvider } from "../api/ApiContext";
import type { AthenaApi } from "../api/client";
import { MockApi } from "../api/mock/MockApi";
import type { Role } from "../api/schemas";
import { AuthProvider } from "../auth/AuthContext";
import { AppRoutes } from "../routes";

export const PASSWORD = "correct-horse-battery";

/** Shows the current path so tests can assert navigation. */
function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname + location.search}</output>;
}

export function renderApp(api: AthenaApi, route = "/") {
  const user = userEvent.setup();
  const utils = render(
    <ApiProvider api={api}>
      <MemoryRouter initialEntries={[route]}>
        <AuthProvider>
          <AppRoutes />
          <Routes>
            <Route path="*" element={<LocationProbe />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </ApiProvider>,
  );
  return { user, ...utils };
}

export interface World {
  api: MockApi;
  admin: { id: string };
  creator: { id: string };
  reader: { id: string };
}

/** A mock backend with one user of each role; nobody signed in. */
export function makeWorld(): World {
  const api = new MockApi();
  const admin = api.insertUser({ email: "admin@example.com", name: "Ada Admin", password: PASSWORD });
  const creator = api.insertUser({ email: "cora@example.com", name: "Cora Creator", password: PASSWORD, role: "creator" });
  const reader = api.insertUser({ email: "reed@example.com", name: "Reed Reader", password: PASSWORD });
  return { api, admin, creator, reader };
}

export function signedIn(world: World, role: Role) {
  const id = role === "admin" ? world.admin.id : role === "creator" ? world.creator.id : world.reader.id;
  world.api.signInAs(id);
  return id;
}

export const locationText = () => document.querySelector('[data-testid="location"]')?.textContent ?? "";
