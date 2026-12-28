import { ArrowRight, Code2 } from "lucide-react";

const STEPS = [
  {
    num: "01",
    title: "Tell us about you",
    body: "Upload your resume and write one line about the job you want and any dealbreakers.",
  },
  {
    num: "02",
    title: "We search and rank",
    body: "Meaning and keyword search find candidates. AI ranking keeps only the jobs that truly fit.",
  },
  {
    num: "03",
    title: "See the proof",
    body: "Every match quotes the job. Every code score links to real lines on GitHub.",
  },
];

export default function Home({ onNavigate }) {
  return (
    <main className="mx-auto max-w-[1100px] px-4 py-12 sm:px-6 sm:py-16">
      <section className="relative mx-auto max-w-2xl text-center">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-10 left-1/2 h-48 w-96 -translate-x-1/2 rounded-full bg-lime-glow opacity-60 blur-3xl"
        />
        <div className="relative">
          <span className="inline-block rounded-full bg-lime-tint px-3.5 py-1 text-xs font-medium text-olive">
            Built for students and early-career developers
          </span>
          <h1 className="mt-5 font-serif text-4xl font-semibold tracking-tight text-ink sm:text-5xl">
            Jobs that fit you, with{" "}
            <span className="rounded-lg bg-lime px-2.5 py-0.5 italic">proof</span>{" "}
            behind every match
          </h1>
          <p className="mx-auto mt-5 max-w-xl text-base text-muted">
            Upload your resume and say what you want. Get a few jobs that really fit,
            each with a reason quoted from the job, and see what your code says about you.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              onClick={() => onNavigate("/jobs")}
              className="inline-flex items-center gap-2 rounded-xl bg-ink px-5 py-3 text-sm font-medium text-white transition-all duration-150 hover:-translate-y-0.5 hover:opacity-90"
            >
              Find my jobs
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => onNavigate("/repo")}
              className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-5 py-3 text-sm font-medium text-ink transition-all duration-150 hover:-translate-y-0.5 hover:shadow-sm"
            >
              <Code2 className="h-4 w-4" aria-hidden="true" />
              Check a GitHub repo
            </button>
          </div>
        </div>
      </section>

      <section className="mt-16 sm:mt-20">
        <p className="text-center text-xs font-semibold tracking-widest text-muted uppercase">
          How it works
        </p>
        <div className="mt-6 grid gap-4 sm:grid-cols-3">
          {STEPS.map((step) => (
            <div
              key={step.num}
              className="rounded-2xl border border-border bg-card p-6 transition-all duration-150 hover:-translate-y-0.5 hover:shadow-sm"
            >
              <p className="font-serif text-2xl font-medium text-ink">{step.num}</p>
              <h2 className="mt-3 text-base font-semibold text-ink">{step.title}</h2>
              <p className="mt-2 text-sm text-muted">{step.body}</p>
            </div>
          ))}
        </div>
      </section>
    </main>
  );
}
