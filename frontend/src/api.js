// Each browser gets a random ID, and the server keeps a private copy of the store for it.
function newSession() {
  return [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

let session;
try {
  session = localStorage.getItem("opsledger") || newSession();
  localStorage.setItem("opsledger", session);
} catch {
  session = newSession();
}

export async function api(path, body) {
  const response = await fetch(`/api/${path}`, {
    method: body ? "POST" : "GET",
    headers: { "X-Session": session, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `The server answered with an error (${response.status}). Try again.`);
  return data;
}
