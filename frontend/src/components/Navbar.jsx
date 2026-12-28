export default function Navbar({ route, onNavigate, user, authChecked, onLogout }) {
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
          active ? "bg-lime-tint text-olive" : "text-muted hover:text-ink"
        }`}
      >
        {label}
      </a>
    );
  };

  return (
    <header className="border-b border-border bg-card">
      <div className="mx-auto flex max-w-[1100px] flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-6">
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
        <nav aria-label="Primary" className="flex flex-wrap items-center gap-1.5 sm:gap-2">
          {navBtn("/jobs", "Find jobs")}
          {navBtn("/repo", "Check a repo")}
          {authChecked && !user && navBtn("/login", "Log in")}
          {authChecked && user && (
            <>
              {navBtn("/history", "History")}
              <span className="px-2 text-xs font-medium text-muted">{user.name}</span>
              <button
                type="button"
                onClick={onLogout}
                className="rounded-full border border-border px-3 py-1 text-xs font-medium text-ink transition-colors duration-150 hover:bg-bg"
              >
                Log out
              </button>
            </>
          )}
        </nav>
      </div>
    </header>
  );
}
