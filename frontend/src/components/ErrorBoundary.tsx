import { Component, type ErrorInfo, type ReactNode } from "react";

interface State {
  failed: boolean;
}

/** Last line of defence: a render error shows a recovery screen, not a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // No PII is logged: only the error and component stack.
    console.error("Athena UI error", error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="page page--narrow" role="alert">
        <h1>Something went wrong</h1>
        <p>The page hit an unexpected error. Your saved data is safe.</p>
        <button type="button" className="btn btn--primary" onClick={() => window.location.assign("/")}>
          Back to dashboard
        </button>
      </div>
    );
  }
}
