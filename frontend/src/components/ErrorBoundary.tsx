import { Component, type ReactNode } from "react";

/** Keeps a rendering bug from blanking the screen; never shows a stack trace. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    console.error("ClaimProof UI error", error);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="flex h-screen items-center justify-center bg-slate-50 p-6">
        <div className="max-w-md rounded-xl border border-slate-200 bg-white p-6 text-center">
          <h1 className="text-base font-semibold text-slate-900">Something went wrong on this screen</h1>
          <p className="mt-2 text-sm text-slate-600">Your case data is safe on the server. Reload to continue.</p>
          <button className="mt-4 rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white" onClick={() => window.location.reload()}>Reload</button>
        </div>
      </div>
    );
  }
}
