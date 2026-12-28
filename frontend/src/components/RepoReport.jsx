import { ChevronRight } from "lucide-react";
import { githubLineUrl } from "../api";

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

export default function RepoReport({ report }) {
  if (!report) return null;

  return (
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
  );
}
