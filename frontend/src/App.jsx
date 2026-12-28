import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "./api";
import Navbar from "./components/Navbar";
import CheckRepo from "./pages/CheckRepo";
import FindJobs from "./pages/FindJobs";
import History from "./pages/History";
import Home from "./pages/Home";
import Login from "./pages/Login";
import Signup from "./pages/Signup";

const ROUTES = new Set(["/", "/jobs", "/repo", "/login", "/signup", "/history"]);

function normalizeRoute(pathname) {
  return ROUTES.has(pathname) ? pathname : "/";
}

export default function App() {
  const [route, setRoute] = useState(() => normalizeRoute(window.location.pathname));
  const [user, setUser] = useState(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [loginNotice, setLoginNotice] = useState("");
  const [sessionKey, setSessionKey] = useState(0);

  useEffect(() => {
    const onPop = () => setRoute(normalizeRoute(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function checkAuth() {
      try {
        const me = await apiRequest("/api/auth/me");
        if (!cancelled) setUser(me);
      } catch {
        if (!cancelled) setUser(null);
      } finally {
        if (!cancelled) setAuthChecked(true);
      }
    }
    checkAuth();
    return () => {
      cancelled = true;
    };
  }, []);

  const navigate = useCallback((target) => {
    const next = normalizeRoute(target);
    if (next !== window.location.pathname) {
      window.history.pushState({}, "", next);
    }
    if (next !== "/login") {
      setLoginNotice("");
    }
    setRoute(next);
  }, []);

  const handleSessionExpired = useCallback(async () => {
    try {
      await apiRequest("/api/auth/logout", { method: "POST" });
    } catch {
      // Ignore logout errors while clearing expired session.
    }
    setUser(null);
    setSessionKey((k) => k + 1);
    setLoginNotice("Your session expired. Please log in again.");
    navigate("/login");
  }, [navigate]);

  const handleLogout = useCallback(async () => {
    try {
      await apiRequest("/api/auth/logout", { method: "POST" });
    } catch {
      // Clear local UI state even if network request fails.
    }
    setUser(null);
    setSessionKey((k) => k + 1);
    if (route === "/history") {
      navigate("/");
    }
  }, [navigate, route]);

  const handleAuthSuccess = useCallback(
    (loggedInUser) => {
      setUser(loggedInUser);
      setLoginNotice("");
      setSessionKey((k) => k + 1);
      navigate("/jobs");
    },
    [navigate]
  );

  return (
    <div className="min-h-screen bg-bg text-ink">
      <Navbar
        route={route}
        onNavigate={navigate}
        user={user}
        authChecked={authChecked}
        onLogout={handleLogout}
      />
      {route === "/jobs" && (
        <FindJobs
          key={`jobs-${sessionKey}`}
          user={user}
          onSessionExpired={handleSessionExpired}
          onNavigate={navigate}
        />
      )}
      {route === "/repo" && (
        <CheckRepo
          key={`repo-${sessionKey}`}
          user={user}
          onSessionExpired={handleSessionExpired}
          onNavigate={navigate}
        />
      )}
      {route === "/login" && (
        <Login
          onSuccess={handleAuthSuccess}
          onNavigate={navigate}
          notice={loginNotice}
        />
      )}
      {route === "/signup" && (
        <Signup onSuccess={handleAuthSuccess} onNavigate={navigate} />
      )}
      {route === "/history" && (
        <History
          key={`hist-${sessionKey}`}
          user={user}
          authChecked={authChecked}
          onSessionExpired={handleSessionExpired}
          onNavigate={navigate}
        />
      )}
      {route === "/" && <Home onNavigate={navigate} />}
    </div>
  );
}
