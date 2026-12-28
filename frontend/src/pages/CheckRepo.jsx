import { useState } from "react";
import { apiRequest } from "../api";
import RepoReport from "../components/RepoReport";

export default function CheckRepo({ user, onSessionExpired, onNavigate }) {
  const [repo, setRepo] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [showLoginLink, setShowLoginLink] = useState(false);
  const [report, setReport] = useState(null);

  async function handleSubmit(e) {
    e.preventDefault();
    const cleaned = repo.trim();
    if (!cleaned) {
      setError("Please enter a public GitHub repository in owner/name format.");
      setShowLoginLink(false);
      return;
    }

    setError("");
    setShowLoginLink(false);
    setReport(null);
    setLoading(true);
    try {
      const data = await apiRequest("/api/evidence", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repo: cleaned }),
      });
      setReport(data);
    } catch (err) {
      if (err.status === 401) {
        onSessionExpired();
        return;
      }
      setError(err.message);
      setShowLoginLink(
        err.status === 429 && !user && err.message.startsWith("Guest daily limit reached")
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="mx-auto max-w-[1100px] px-4 py-8 sm:px-6 sm:py-10">
      <h1 className="font-serif text-3xl font-semibold tracking-tight text-ink sm:text-4xl">
        What the <span className="rounded-lg bg-lime px-2 py-0.5 italic">code</span> says
      </h1>
      <p className="mt-1.5 text-sm text-muted">
        Scores come only from files the agent actually read.
      </p>

      <form
        onSubmit={handleSubmit}
        className="mt-6 flex flex-col gap-3 rounded-2xl border border-border bg-card p-3 sm:flex-row sm:items-center"
      >
        <label htmlFor="repo-input" className="sr-only">
          GitHub repository (owner/name)
        </label>
        <input
          id="repo-input"
          type="text"
          value={repo}
          onChange={(e) => setRepo(e.target.value)}
          placeholder="owner/name (e.g., ArpanaKumari07/Nishraa)"
          className="flex-1 rounded-xl border border-border bg-bg px-3.5 py-2.5 font-mono text-sm text-ink placeholder:text-muted focus:border-ink focus:outline-none"
        />
        <button
          type="submit"
          disabled={loading}
          className="rounded-xl bg-ink px-5 py-2.5 text-sm font-medium text-white transition-opacity duration-150 hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loading ? "Checking repo..." : "Check repo"}
        </button>
      </form>

      {loading && (
        <div className="mt-4 flex items-center gap-2.5 rounded-2xl border border-border bg-card px-4 py-3 text-sm text-muted">
          <span aria-hidden="true" className="h-2 w-2 animate-pulse rounded-full bg-bar" />
          Inspecting files, commits, and generating questions — this can take about 2 minutes.
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-err-fg/20 bg-err-bg px-4 py-3 text-sm text-err-fg"
        >
          <span>{error}</span>
          {showLoginLink && (
            <a
              href="/login"
              onClick={(e) => {
                e.preventDefault();
                onNavigate("/login");
              }}
              className="font-semibold text-err-fg underline"
            >
              Log in
            </a>
          )}
        </div>
      )}

      {!loading && report && <RepoReport report={report} />}
    </main>
  );
}
