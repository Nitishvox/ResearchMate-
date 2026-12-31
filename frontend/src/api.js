// Set VITE_API_URL (for example https://my-backend.onrender.com) to call a
// backend on another host. When it is empty, relative /api paths are used
// (local dev server proxy or a Vercel rewrite).
const API_BASE = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");

async function request(path, options) {
  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, options);
  } catch {
    throw new Error(
      "Cannot reach the server. Start the backend on port 8000 and try again."
    );
  }

  if (!response.ok) {
    let detail = `Request failed (HTTP ${response.status}).`;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") {
        detail = data.detail;
      } else if (Array.isArray(data.detail)) {
        detail = data.detail.map((item) => item.msg).join(" ");
      }
    } catch {
      // Keep the default message.
    }
    throw new Error(detail);
  }

  if (response.status === 204) {
    return null;
  }
  return response.json();
}

export function getHealth() {
  return request("/api/health");
}

export function listResearch() {
  return request("/api/research");
}

export function getResearch(id) {
  return request(`/api/research/${encodeURIComponent(id)}`);
}

export function deleteResearch(id) {
  return request(`/api/research/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function createResearch(topic, maxResults, focusAreas = []) {
  return request("/api/research", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ topic, max_results: maxResults, focus_areas: focusAreas }),
  });
}

export function askResearch(id, question) {
  return request(`/api/research/${encodeURIComponent(id)}/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
}
