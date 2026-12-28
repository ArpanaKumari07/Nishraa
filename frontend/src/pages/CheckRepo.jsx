import { useState } from "react";
import { ChevronRight } from "lucide-react";
import { apiRequest, githubLineUrl } from "../api";

const AREA_LABELS = {
  design: "Design",
  edge_cases: "Edge cases",
  tests: "Tests",
  docs: "Docs",
};

function ScoreBar({ score }) {
  return (
    <div className="mt-3 grid grid-cols-5 gap-1.5" aria-hidden="true">
      {[1, 2, 3, 4, 5].map((n) => (
        <div
          key={n}
          className={`h-1.5 rounded-full ${score !== null && n <= score ? "bg-bar" : "bg-border"}`}
        />
      ))}
    </div>
  );
}

export default function CheckRepo() {
  const [repo, setRepo] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [report, setReport] = useState(null);

  async function handleSubmit(e) {
    e.preventDefault();
    const cleaned = repo.trim();
    if (!cleaned) {
      setError("Please enter a public GitHub repository in owner/name format.");
      return;
    }

    setError("");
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
      setError(err.message);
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
          className="mt-4 rounded-2xl border border-err-fg/20 bg-err-bg px-4 py-3 text-sm text-err-fg"
        >
          {error}
        </div>
      )}

      {!loading && report && (
        <>
          <p className="mt-3 text-xs text-muted">
            Repository: <span className="font-mono text-ink">{report.repo}</span> · Evidence dropped:{" "}
            {report.evidence_dropped ?? 0}
          </p>

          <section className="mt-5 grid gap-4 sm:grid-cols-2">
            {(report.areas || []).map((area) => {
              const title = AREA_LABELS[area.area] || area.area;
              const hasScore = area.score !== null && area.score !== undefined;

              return (
                <article
                  key={area.area}
                  className="rounded-2xl border border-border bg-card p-5 transition-all duration-150 hover:-translate-y-0.5 hover:shadow-sm"
                >
                  <div className="flex items-baseline justify-between gap-3">
                    <h2 className="text-base font-semibold text-ink">{title}</h2>
                    {hasScore ? (
                      <span className="font-serif text-2xl font-semibold text-ink">
                        {area.score}/5
                      </span>
                    ) : (
                      <span className="text-xs font-medium text-muted">Not enough evidence</span>
                    )}
                  </div>

                  <ScoreBar score={hasScore ? area.score : null} />

                  <p className="mt-3 text-sm text-muted">{area.summary}</p>

                  {(area.evidence || []).length > 0 && (
                    <ul className="mt-3 space-y-2">
                      {area.evidence.map((ev, idx) => (
                        <li
                          key={`${ev.file}-${ev.start_line}-${idx}`}
                          className="flex flex-wrap items-baseline gap-2 text-xs"
                        >
                          <a
                            href={githubLineUrl(report.repo, ev.file, ev.start_line, ev.end_line)}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-md bg-lime-tint px-2 py-0.5 font-mono font-medium text-olive hover:underline"
                          >
                            {ev.file} L{ev.start_line}-{ev.end_line}
                          </a>
                          <span className="text-muted">{ev.note}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </article>
              );
            })}
          </section>

          <section className="mt-10">
            <h2 className="font-serif text-2xl font-semibold text-ink">
              Questions to ask about this code
            </h2>
            <p className="mt-1 text-sm text-muted">
              Each one comes from a real choice in the code.
            </p>

            <div className="mt-4 space-y-3">
              {(report.questions || []).length === 0 && (
                <p className="rounded-2xl border border-border bg-card px-4 py-3 text-sm text-muted">
                  Not enough code was read to generate code-specific questions.
                </p>
              )}
              {(report.questions || []).map((q, idx) => (
                <details
                  key={`${q.file}-${q.start_line}-${idx}`}
                  open={idx === 0}
                  className="group rounded-2xl border border-border bg-card p-4"
                >
                  <summary className="flex cursor-pointer list-none items-center gap-2 text-sm font-semibold text-ink">
                    <ChevronRight
                      className="h-4 w-4 shrink-0 text-muted transition-transform duration-150 group-open:rotate-90"
                      aria-hidden="true"
                    />
                    <span>{q.question}</span>
                  </summary>
                  <div className="mt-3 border-t border-border pt-3 pl-6">
                    <p className="mb-2 text-xs text-muted">
                      Source:{" "}
                      <a
                        href={githubLineUrl(report.repo, q.file, q.start_line, q.end_line)}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-md bg-lime-tint px-2 py-0.5 font-mono font-medium text-olive hover:underline"
                      >
                        {q.file} L{q.start_line}-{q.end_line}
                      </a>
                    </p>
                    <p className="text-xs font-medium text-muted">A good answer mentions:</p>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-sm text-muted">
                      {(q.good_answer_mentions || []).map((point, pIdx) => (
                        <li key={pIdx}>{point}</li>
                      ))}
                    </ul>
                  </div>
                </details>
              ))}
            </div>
          </section>
        </>
      )}
    </main>
  );
}
