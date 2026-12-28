import { ChevronRight } from "lucide-react";

function fitBadge(score) {
  if (score >= 8) {
    return { label: "Strong fit", cls: "bg-strong-bg text-strong-fg" };
  }
  return { label: "Fit", cls: "bg-fit-bg text-fit-fg" };
}

export default function MatchResults({ matches = [], setAside = [] }) {
  return (
    <div className="space-y-4">
      {matches.length === 0 && (
        <div className="rounded-2xl border border-border bg-card p-6">
          <p className="text-base font-medium text-ink">No good matches right now</p>
          <p className="mt-1 text-sm text-muted">
            Try broadening your wishes (for example, remove remote-only or a dealbreaker).
          </p>
        </div>
      )}

      {matches.slice(0, 5).map((job) => {
        const badge = fitBadge(job.score);
        const showRemote = job.remote && !(job.location || "").toLowerCase().includes("remote");
        const meta = [
          job.company || "Unknown company",
          showRemote ? "Remote" : null,
          job.location || null,
        ]
          .filter(Boolean)
          .join(" · ");

        return (
          <article
            key={job.job_id}
            className="rounded-2xl border border-border bg-card p-5 transition-all duration-150 hover:-translate-y-0.5 hover:shadow-sm"
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-ink">{job.title}</h2>
                <p className="mt-0.5 text-xs text-muted">{meta}</p>
              </div>
              <div className="flex items-center gap-2">
                <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${badge.cls}`}>
                  {badge.label}
                </span>
                <span className="text-xs font-medium text-muted">{job.score}/10</span>
              </div>
            </div>

            <p className="mt-3 text-sm text-ink">{job.why_it_fits}</p>

            {job.quote && (
              <blockquote className="mt-3 rounded-xl bg-bg px-3.5 py-2.5 text-sm italic text-muted">
                &ldquo;{job.quote}&rdquo;
              </blockquote>
            )}

            <p className="mt-3 text-xs text-muted">
              <span className="font-semibold text-ink">Check:</span> {job.what_to_check}
            </p>
          </article>
        );
      })}

      {setAside.length > 0 && (
        <details className="group rounded-2xl border border-border bg-card p-4">
          <summary className="flex cursor-pointer list-none items-center gap-2 text-sm font-medium text-ink">
            <ChevronRight
              className="h-4 w-4 shrink-0 text-muted transition-transform duration-150 group-open:rotate-90"
              aria-hidden="true"
            />
            <span>Set aside ({setAside.length})</span>
          </summary>
          <ul className="mt-3 space-y-2 border-t border-border pt-3">
            {setAside.map((item) => (
              <li
                key={`${item.job_id}-${item.reason}`}
                className="flex flex-wrap items-center justify-between gap-2 text-sm"
              >
                <span className="text-ink">
                  {item.title}
                  {item.company ? ` — ${item.company}` : ""}
                </span>
                <span className="rounded-full bg-aside-bg px-2.5 py-0.5 text-xs text-aside-fg">
                  {item.reason}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
