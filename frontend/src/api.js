const TIMEOUT_MS = 180_000;

function getVisitorId() {
  let id = sessionStorage.getItem("nishraa_visitor_id");
  if (!id) {
    id = crypto.randomUUID ? crypto.randomUUID() : String(Date.now());
    sessionStorage.setItem("nishraa_visitor_id", id);
  }
  return id;
}

export function githubLineUrl(repo, filePath, start, end) {
  const encodedPath = filePath
    .replace(/^\/+/, "")
    .split("/")
    .map((part) => encodeURIComponent(part))
    .join("/");
  return `https://github.com/${repo}/blob/HEAD/${encodedPath}#L${start}-L${end}`;
}

function friendlyError(status, detail) {
  if (status === 400) return detail || "Please check your PDF file (must be a valid PDF under 5 MB).";
  if (status === 422) return detail || "Please check your input and try again.";
  if (status === 429) return detail || "Rate limit reached. Please wait a bit and try again.";
  if (status === 502) return "The AI or GitHub service is busy right now. Please try again.";
  if (status === 503) return detail || "The job database is unavailable right now. Please try again.";
  if (status >= 500) return "Something went wrong on the server. Please try again.";
  return detail || `Request failed (${status}).`;
}

export async function apiRequest(path, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  const headers = {
    ...(options.headers || {}),
    "X-Visitor-Id": getVisitorId(),
  };

  try {
    const resp = await fetch(path, {
      ...options,
      headers,
      signal: controller.signal,
    });
    let body = null;
    try {
      body = await resp.json();
    } catch {
      body = null;
    }
    if (!resp.ok) {
      throw new Error(friendlyError(resp.status, body?.detail));
    }
    return body;
  } catch (err) {
    if (err.name === "AbortError") {
      throw new Error("This request took longer than 3 minutes and timed out. Please try again.");
    }
    if (err instanceof TypeError) {
      throw new Error("Could not reach the server. Please check that the API is running.");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}
