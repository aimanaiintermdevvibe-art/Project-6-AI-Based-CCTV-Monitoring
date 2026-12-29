// API server address, set at build time when the dashboard is hosted separately
// (VITE_API_BASE=https://monitorapi.example.com). Empty: same server as the dashboard.
export const API_BASE = (import.meta.env.VITE_API_BASE || "").replace(/\/+$/, "");

// server paths ("/api/...") -> full address of the API server
export const apiUrl = (path) => (path && path.startsWith("/api") ? API_BASE + path : path);

export function wsUrl(path) {
  if (API_BASE) return API_BASE.replace(/^http/, "ws") + path;
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${window.location.host}${path}`;
}

async function request(method, url, body) {
  url = apiUrl(url);
  const opts = { method, headers: {} };
  if (body instanceof FormData) {
    opts.body = body;
  } else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(url, opts);
  let data = null;
  const text = await res.text();
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const msg = (data && data.detail) || (typeof data === "string" && data) || res.statusText;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export const api = {
  health: () => request("GET", "/api/health"),
  settings: () => request("GET", "/api/settings"),
  videos: () => request("GET", "/api/videos"),
  deleteVideo: (id) => request("DELETE", `/api/videos/${id}`),
  employees: () => request("GET", "/api/employees"),
  saveEmployees: (list) => request("PUT", "/api/employees", list),
  zones: (key) => request("GET", `/api/zones/${encodeURIComponent(key)}`),
  saveZones: (key, zones) => request("PUT", `/api/zones/${encodeURIComponent(key)}`, zones),
  sessions: () => request("GET", "/api/sessions"),
  startSession: (body) => request("POST", "/api/sessions", body),
  stopSession: (id) => request("POST", `/api/sessions/${id}/stop`),
  replay: (id, start) =>
    request("POST", `/api/sessions/${id}/replay${start ? `?start=${start.toFixed(4)}` : ""}`),
  wall: (id) => request("GET", `/api/sessions/${id}/wall`),
  deleteSession: (id) => request("DELETE", `/api/sessions/${id}`),
};

// Upload with progress (fetch has no upload progress events)
export function uploadVideo(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const fd = new FormData();
    fd.append("file", file);
    xhr.open("POST", apiUrl("/api/videos"));
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      let data = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        /* ignore */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new Error((data && data.detail) || `Upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Upload failed - is the server running?"));
    xhr.send(fd);
  });
}

export const exportUrl = (sid, kind) => apiUrl(`/api/sessions/${sid}/export/${kind}`);
export const thumbUrl = (vid) => apiUrl(`/api/videos/${vid}/thumb`);

export const videoFileUrl = (vid) => apiUrl(`/api/videos/${vid}/file`);
export const videoAnalyzedUrl = (vid) => apiUrl(`/api/videos/${vid}/analyzed`);
export const sessionVideoUrl = (id) => apiUrl(`/api/sessions/${id}/video`);
