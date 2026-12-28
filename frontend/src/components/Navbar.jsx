export default function Navbar({ route, onNavigate }) {
  const navBtn = (target, label) => {
    const active = route === target;
    return (
      <a
        href={target}
        onClick={(e) => {
          e.preventDefault();
          onNavigate(target);
        }}
        className={`rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors duration-150 ${
          active
            ? "bg-lime-tint text-olive"
            : "text-muted hover:text-ink"
        }`}
      >
        {label}
      </a>
    );
  };

  return (
    <header className="border-b border-border bg-card">
      <div className="mx-auto flex max-w-[1100px] items-center justify-between px-4 py-4 sm:px-6">
        <a
          href="/"
          onClick={(e) => {
            e.preventDefault();
            onNavigate("/");
          }}
          className="font-serif text-xl font-semibold tracking-tight text-ink"
        >
          Nishraa
        </a>
        <nav aria-label="Primary" className="flex items-center gap-2">
          {navBtn("/jobs", "Find jobs")}
          {navBtn("/repo", "Check a repo")}
        </nav>
      </div>
    </header>
  );
}
