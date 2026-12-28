import { useEffect, useState } from "react";
import Navbar from "./components/Navbar";
import CheckRepo from "./pages/CheckRepo";
import FindJobs from "./pages/FindJobs";
import Home from "./pages/Home";

function normalizeRoute(pathname) {
  if (pathname === "/jobs") return "/jobs";
  if (pathname === "/repo") return "/repo";
  return "/";
}

export default function App() {
  const [route, setRoute] = useState(() => normalizeRoute(window.location.pathname));

  useEffect(() => {
    const onPop = () => setRoute(normalizeRoute(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  function navigate(target) {
    const next = normalizeRoute(target);
    if (next !== window.location.pathname) {
      window.history.pushState({}, "", next);
    }
    setRoute(next);
  }

  return (
    <div className="min-h-screen bg-bg text-ink">
      <Navbar route={route} onNavigate={navigate} />
      {route === "/jobs" && <FindJobs />}
      {route === "/repo" && <CheckRepo />}
      {route === "/" && <Home onNavigate={navigate} />}
    </div>
  );
}
