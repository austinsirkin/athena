import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { errorMessage, isApiError } from "../api/errors";
import { useAuth } from "../auth/AuthContext";
import { safeNextPath } from "../auth/guards";
import { TextField } from "../components/Field";
import { Notice } from "../components/Feedback";
import { Logo } from "../components/Logo";
import {
  EMAIL_MAX,
  NAME_MAX,
  PASSWORD_MAX,
  PASSWORD_MIN,
  hasErrors,
  normalizeEmail,
  validateEmail,
  validateLoginPassword,
  validateName,
  validatePassword,
} from "../lib/validation";

type Errors = Partial<Record<"email" | "password" | "name" | "confirm", string>>;

function AuthLayout({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="auth">
      <div className="auth__card">
        <div className="auth__brand">
          <Logo linked={false} />
        </div>
        <h1>{title}</h1>
        {children}
      </div>
      <p className="auth__tagline">Case management for clinical teams.</p>
    </div>
  );
}

function serverFieldErrors(error: unknown): Errors {
  if (!isApiError(error)) return {};
  const out: Errors = {};
  for (const key of ["email", "password", "name"] as const) {
    const message = error.fieldErrors[key]?.[0];
    if (message) out[key] = message;
  }
  return out;
}

export function LoginPage() {
  const { login, state } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const next: Errors = { email: validateEmail(email), password: validateLoginPassword(password) };
    setErrors(next);
    setFormError(null);
    if (hasErrors(next)) return;
    setBusy(true);
    try {
      await login({ email: normalizeEmail(email), password });
      navigate(safeNextPath(params.get("next")), { replace: true });
    } catch (error) {
      setPassword("");
      setErrors(serverFieldErrors(error));
      setFormError(errorMessage(error));
      setBusy(false);
    }
  };

  return (
    <AuthLayout title="Sign in">
      {state.status === "signed_out" && state.error && <Notice kind="info">{state.error}</Notice>}
      {formError && <Notice kind="error" focusOnShow>{formError}</Notice>}
      <form onSubmit={submit} noValidate>
        <TextField
          label="Email"
          type="email"
          name="email"
          autoComplete="username"
          inputMode="email"
          maxLength={EMAIL_MAX}
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={errors.email}
          required
        />
        <TextField
          label="Password"
          type="password"
          name="password"
          autoComplete="current-password"
          maxLength={PASSWORD_MAX}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={errors.password}
          required
        />
        <button type="submit" className="btn btn--primary btn--block" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
      <p className="auth__switch">
        New to Athena? <Link to="/signup">Create an account</Link>
      </p>
    </AuthLayout>
  );
}

export function SignupPage() {
  const { signup } = useAuth();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const next: Errors = {
      name: validateName(name),
      email: validateEmail(email),
      password: validatePassword(password, { email, name }),
      confirm: confirm !== password ? "Passwords don't match." : undefined,
    };
    setErrors(next);
    setFormError(null);
    if (hasErrors(next)) return;
    setBusy(true);
    try {
      await signup({ name: name.trim(), email: normalizeEmail(email), password });
      navigate("/", { replace: true });
    } catch (error) {
      setErrors(serverFieldErrors(error));
      setFormError(errorMessage(error));
      setBusy(false);
    }
  };

  return (
    <AuthLayout title="Create your account">
      {formError && <Notice kind="error" focusOnShow>{formError}</Notice>}
      <form onSubmit={submit} noValidate>
        <TextField label="Full name" name="name" autoComplete="name" maxLength={NAME_MAX} value={name} onChange={(e) => setName(e.target.value)} error={errors.name} required />
        <TextField
          label="Work email"
          type="email"
          name="email"
          autoComplete="email"
          inputMode="email"
          hint="Your email is your username."
          maxLength={EMAIL_MAX}
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={errors.email}
          required
        />
        <TextField
          label="Password"
          type="password"
          name="new-password"
          autoComplete="new-password"
          hint={`At least ${PASSWORD_MIN} characters.`}
          maxLength={PASSWORD_MAX}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={errors.password}
          required
        />
        <TextField
          label="Confirm password"
          type="password"
          name="confirm-password"
          autoComplete="new-password"
          maxLength={PASSWORD_MAX}
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          error={errors.confirm}
          required
        />
        <button type="submit" className="btn btn--primary btn--block" disabled={busy}>
          {busy ? "Creating account…" : "Create account"}
        </button>
      </form>
      <p className="auth__switch">
        Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </AuthLayout>
  );
}
