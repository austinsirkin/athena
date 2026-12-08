import { Route, Routes } from "react-router";

import { RedirectIfSignedIn, RequireAuth, RequireRole } from "./auth/guards";
import { AppShell } from "./layout/AppShell";
import { LoginPage, SignupPage } from "./pages/AuthPages";
import { CaseFormPage } from "./pages/CaseFormPage";
import { CasePage } from "./pages/CasePage";
import { CasesPage } from "./pages/CasesPage";
import { DashboardPage } from "./pages/DashboardPage";
import { NotFoundPage } from "./pages/ErrorPages";
import { FieldsAdminPage } from "./pages/FieldsAdminPage";
import { PermissionsPage } from "./pages/PermissionsPage";
import { ProjectFormPage, ProjectPage, ProjectsPage } from "./pages/ProjectPages";
import { TagsAdminPage } from "./pages/TagsAdminPage";
import { ProfileRedirect, UserEditPage, UserPage, UsersPage } from "./pages/UserPages";

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<RedirectIfSignedIn><LoginPage /></RedirectIfSignedIn>} />
      <Route path="/signup" element={<RedirectIfSignedIn><SignupPage /></RedirectIfSignedIn>} />
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route index element={<DashboardPage />} />
        <Route path="cases" element={<CasesPage />} />
        <Route path="cases/new" element={<RequireRole role="creator"><CaseFormPage mode="create" /></RequireRole>} />
        <Route path="cases/:id" element={<CasePage />} />
        <Route path="cases/:id/edit" element={<RequireRole role="creator"><CaseFormPage mode="edit" /></RequireRole>} />
        <Route path="projects" element={<ProjectsPage />} />
        <Route path="projects/new" element={<RequireRole role="admin"><ProjectFormPage mode="create" /></RequireRole>} />
        <Route path="projects/:id" element={<ProjectPage />} />
        <Route path="projects/:id/edit" element={<RequireRole role="admin"><ProjectFormPage mode="edit" /></RequireRole>} />
        <Route path="users" element={<UsersPage />} />
        <Route path="users/:id" element={<UserPage />} />
        <Route path="users/:id/edit" element={<UserEditPage />} />
        <Route path="profile" element={<ProfileRedirect />} />
        <Route path="admin/permissions" element={<RequireRole role="admin"><PermissionsPage /></RequireRole>} />
        <Route path="admin/tags" element={<RequireRole role="admin"><TagsAdminPage /></RequireRole>} />
        <Route path="admin/fields" element={<RequireRole role="admin"><FieldsAdminPage /></RequireRole>} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
