import { useEffect, useState } from "react";
import { apiRequest } from "../api";
import MatchResults from "../components/MatchResults";
import RepoReport from "../components/RepoReport";

function summarizeItem(item) {
  if (item.type === "match") {
    const matches = item.result?.matches || [];
    const aside = item.result?.set_aside || [];
    const matchWord = matches.length === 1 ? "match" : "matches";
    const top = matches[0]?.title ? `Top: ${matches[0].title}` : "No matches kept";
    return `${matches.length} ${matchWord}, ${aside.length} set aside · ${top}`;
  }
  return item.result?.repo || "GitHub repository report";
}

function formatDate(iso) {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function History({ user, authChecked, onSessionExpired, onNavigate }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);
  const [confirmId, setConfirmId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);

  useEffect(() => {
    if (!authChecked) return;
    if (!user) {
      onNavigate("/login", { replace: true });
      return;
    }

    let cancelled = false;
    async function load() {
      setLoading(true);
      setError("");
      try {
        const data = await apiRequest("/api/history");
        if (!cancelled) {
          setItems(data.items || []);
        }
      } catch (err) {
        if (err.status === 401) {
          onSessionExpired();
          return;
        }
        if (!cancelled) setError(err.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [user, authChecked, onNavigate, onSessionExpired]);

  async function handleDelete(itemId) {
    setDeletingId(itemId);
    setError("");
    try {
      await apiRequest(`/api/history/${itemId}`, { method: "DELETE" });
      setItems((prev) => prev.filter((item) => item.id !== itemId));
      if (selected?.id === itemId) setSelected(null);
      setConfirmId(null);
    } catch (err) {
      if (err.status === 401) {
        onSessionExpired();
        return;
      }
      setError(err.message);
    } finally {
      setDeletingId(null);
    }
  }

  if (!authChecked || !user) {
    return null;
  }

  return (
    <main className="mx-auto max-w-[1100px] px-4 py-8 sm:px-6 sm:py-10">
      <h1 className="font-serif text-3xl font-semibold tracking-tight text-ink sm:text-4xl">
        Saved <span className="rounded-lg bg-lime px-2 py-0.5 italic">history</span>
      </h1>
      <p className="mt-1.5 text-sm text-muted">
        Your newest 20 job matches and GitHub repo reports. Resumes are never saved.
      </p>

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-2xl border border-err-fg/20 bg-err-bg px-4 py-3 text-sm text-err-fg"
        >
          {error}
        </div>
      )}

      {loading && (
        <p className="mt-6 text-sm text-muted">Loading your saved results...</p>
      )}

      {!loading && items.length === 0 && !error && (
        <div className="mt-6 rounded-2xl border border-border bg-card p-6">
          <p className="text-base font-medium text-ink">No saved results yet</p>
          <p className="mt-1 text-sm text-muted">
            Run a job match or check a GitHub repo while logged in and it will appear here.
          </p>
        </div>
      )}

      {!loading && items.length > 0 && (
        <div className="mt-6 space-y-3">
          {items.map((item) => {
            const isOpen = selected?.id === item.id;
            const isConfirming = confirmId === item.id;

            return (
              <div
                key={item.id}
                className="rounded-2xl border border-border bg-card p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-full bg-lime-tint px-2.5 py-0.5 text-xs font-medium text-olive">
                        {item.type === "match" ? "Job match" : "GitHub repo"}
                      </span>
                      <span className="text-xs text-muted">{formatDate(item.created_at)}</span>
                    </div>
                    <p className="mt-1.5 text-sm font-medium text-ink">{summarizeItem(item)}</p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setSelected(isOpen ? null : item)}
                      className="rounded-xl border border-border px-3 py-1.5 text-xs font-medium text-ink hover:bg-bg"
                    >
                      {isOpen ? "Hide" : "Open"}
                    </button>

                    {!isConfirming ? (
                      <button
                        type="button"
                        onClick={() => setConfirmId(item.id)}
                        className="rounded-xl border border-border px-3 py-1.5 text-xs font-medium text-err-fg hover:bg-err-bg"
                      >
                        Delete
                      </button>
                    ) : (
                      <>
                        <button
                          type="button"
                          disabled={deletingId === item.id}
                          onClick={() => handleDelete(item.id)}
                          className="rounded-xl bg-err-fg px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
                        >
                          {deletingId === item.id ? "Deleting..." : "Confirm delete"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmId(null)}
                          className="rounded-xl border border-border px-3 py-1.5 text-xs font-medium text-muted hover:text-ink"
                        >
                          Cancel
                        </button>
                      </>
                    )}
                  </div>
                </div>

                {isOpen && (
                  <div className="mt-4 border-t border-border pt-4">
                    {item.type === "match" ? (
                      <MatchResults
                        matches={item.result?.matches || []}
                        setAside={item.result?.set_aside || []}
                      />
                    ) : (
                      <RepoReport report={item.result} />
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </main>
  );
}
