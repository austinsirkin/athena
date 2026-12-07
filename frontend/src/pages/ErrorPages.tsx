import { Link } from "react-router";

export function NotFoundPage({ what = "page" }: { what?: string }) {
  return (
    <section className="page page--narrow">
      <h1>Not found</h1>
      <p>We couldn't find that {what}. It may have been deleted, or the link may be wrong.</p>
      <Link to="/" className="btn btn--secondary">
        Back to dashboard
      </Link>
    </section>
  );
}

export function ForbiddenPage() {
  return (
    <section className="page page--narrow">
      <h1>Not allowed</h1>
      <p>Your role doesn't include this page. An Admin can change your permissions.</p>
      <Link to="/" className="btn btn--secondary">
        Back to dashboard
      </Link>
    </section>
  );
}
