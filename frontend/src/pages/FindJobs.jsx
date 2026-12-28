import { useState } from "react";
import { FileText, Upload } from "lucide-react";
import { apiRequest } from "../api";
import MatchResults from "../components/MatchResults";

const MAX_BYTES = 5 * 1024 * 1024;
const WAIT_STEPS = [
  "Reading your resume",
  "Searching jobs",
  "Ranking with reasons",
];

function ProfileCard({ profile }) {
  const skills = profile.skills || [];
  const shownSkills = skills.slice(0, 5);
  const extraCount = skills.length - shownSkills.length;

  return (
    <section className="rounded-2xl border border-border bg-card p-5">
      <h2 className="text-sm font-semibold text-ink">Your profile</h2>

      <div className="mt-4">
        <p className="text-xs font-medium text-muted">Skills</p>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {shownSkills.map((s) => (
            <span
              key={s}
              className="rounded-full bg-lime-tint px-2.5 py-0.5 text-xs font-medium text-olive"
            >
              {s}
            </span>
          ))}
          {extraCount > 0 && (
            <span className="rounded-full border border-border px-2.5 py-0.5 text-xs text-muted">
              +{extraCount} more
            </span>
          )}
        </div>
      </div>

      <div className="mt-4">
        <p className="text-xs font-medium text-muted">Looking for</p>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {(profile.roles_wanted || []).map((r) => (
            <span
              key={r}
              className="rounded-full border border-border px-2.5 py-0.5 text-xs text-ink"
            >
              {r}
            </span>
          ))}
          {profile.remote_only && (
            <span className="rounded-full border border-border px-2.5 py-0.5 text-xs text-ink">
              Remote
            </span>
          )}
        </div>
      </div>

      {(profile.dealbreakers || []).length > 0 && (
        <div className="mt-4">
          <p className="text-xs font-medium text-muted">Dealbreakers</p>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {profile.dealbreakers.map((d) => (
              <span
                key={d}
                className="rounded-full bg-err-bg px-2.5 py-0.5 text-xs font-medium text-err-fg"
              >
                No {d}
              </span>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}

export default function FindJobs({ user, onSessionExpired, onNavigate }) {
  const [file, setFile] = useState(null);
  const [wishes, setWishes] = useState("");
  const [dragging, setDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [showLoginLink, setShowLoginLink] = useState(false);
  const [result, setResult] = useState(null);

  function pickFile(chosen) {
    if (!chosen) return;
    if (!chosen.name.toLowerCase().endsWith(".pdf")) {
      setError("Please upload a .pdf file.");
      setShowLoginLink(false);
      return;
    }
    if (chosen.size > MAX_BYTES) {
      setError("Resume PDF must be 5 MB or smaller.");
      setShowLoginLink(false);
      return;
    }
    setError("");
    setShowLoginLink(false);
    setFile(chosen);
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (!file) {
      setError("Please upload a PDF resume first.");
      setShowLoginLink(false);
      return;
    }
    if (!wishes.trim()) {
      setError("Please write one line about what kind of job you want.");
      setShowLoginLink(false);
      return;
    }

    setError("");
    setShowLoginLink(false);
    setResult(null);
    setLoading(true);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("wishes", wishes.trim());
      const data = await apiRequest("/api/match", { method: "POST", body: form });
      setResult(data);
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

  const matches = result?.matches || [];
  const setAside = result?.set_aside || [];

  return (
    <main className="mx-auto max-w-[1100px] px-4 py-8 sm:px-6 sm:py-10">
      <h1 className="font-serif text-3xl font-semibold tracking-tight text-ink sm:text-4xl">
        Your <span className="rounded-lg bg-lime px-2 py-0.5 italic">best</span> matches
      </h1>
      <p className="mt-1.5 text-sm text-muted">
        {result
          ? `${matches.length} job${matches.length === 1 ? "" : "s"} fit from a sample of 4,900 jobs.`
          : "Upload your resume and describe what you want."}
      </p>

      <div className="mt-7 grid gap-6 lg:grid-cols-[310px_1fr] lg:items-start">
        <div className="space-y-4">
          <form
            onSubmit={handleSubmit}
            className="rounded-2xl border border-border bg-card p-5"
          >
            <label htmlFor="resume-upload" className="block text-xs font-medium text-muted">
              Resume (PDF, max 5 MB)
            </label>
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                pickFile(e.dataTransfer.files?.[0]);
              }}
              className={`mt-2 rounded-xl border border-dashed p-3 transition-colors duration-150 focus-within:ring-2 focus-within:ring-ink focus-within:ring-offset-1 ${
                dragging ? "border-ink bg-lime-tint/40" : "border-border bg-bg"
              }`}
            >
              <input
                id="resume-upload"
                type="file"
                accept=".pdf,application/pdf"
                className="sr-only"
                onChange={(e) => pickFile(e.target.files?.[0])}
              />
              <label
                htmlFor="resume-upload"
                className="flex cursor-pointer items-center justify-between gap-2 text-sm"
              >
                <span className="flex min-w-0 items-center gap-2 text-ink">
                  {file ? (
                    <FileText className="h-4 w-4 shrink-0 text-olive" aria-hidden="true" />
                  ) : (
                    <Upload className="h-4 w-4 shrink-0 text-muted" aria-hidden="true" />
                  )}
                  <span className="truncate">{file ? file.name : "Drop PDF or choose file"}</span>
                </span>
                <span className="shrink-0 text-xs font-medium text-muted underline">
                  {file ? "Change" : "Browse"}
                </span>
              </label>
            </div>

            <label htmlFor="wishes-input" className="mt-4 block text-xs font-medium text-muted">
              What you want
            </label>
            <textarea
              id="wishes-input"
              rows={3}
              maxLength={500}
              value={wishes}
              onChange={(e) => setWishes(e.target.value)}
              placeholder="Backend or AI internship, remote, no fintech"
              className="mt-1.5 w-full rounded-xl border border-border bg-card px-3 py-2 text-sm text-ink placeholder:text-muted focus:border-ink focus:outline-none"
            />

            <p className="mt-2 text-xs text-muted">
              {user
                ? "Your resume text is sent to Google Gemini (remove your phone number and address first). Job results are saved in History, never your resume."
                : "Your resume text is sent to Google Gemini (remove your phone number and address first). Nothing is saved for guests."}
            </p>

            <button
              type="submit"
              disabled={loading}
              className="mt-4 w-full rounded-xl bg-ink px-4 py-2.5 text-sm font-medium text-white transition-opacity duration-150 hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? "Finding matches..." : "Find my jobs"}
            </button>
          </form>

          {result?.profile && <ProfileCard profile={result.profile} />}
        </div>

        <div className="space-y-4">
          {error && (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-err-fg/20 bg-err-bg px-4 py-3 text-sm text-err-fg"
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

          {loading && (
            <div className="rounded-2xl border border-border bg-card p-6">
              <p className="text-sm font-medium text-ink">Working on your matches…</p>
              <ul className="mt-4 space-y-2.5">
                {WAIT_STEPS.map((step) => (
                  <li key={step} className="flex items-center gap-2.5 text-sm text-muted">
                    <span
                      aria-hidden="true"
                      className="h-2 w-2 animate-pulse rounded-full bg-bar"
                    />
                    {step}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {!loading && result && <MatchResults matches={matches} setAside={setAside} />}
        </div>
      </div>
    </main>
  );
}
