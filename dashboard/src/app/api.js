/**
 * API helper — all calls to the cooking engine backend.
 */

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function request(path, options = {}) {
  const url = `${API_BASE}${path}`;
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...options.headers },
    ...options,
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(`API ${res.status}: ${body}`);
  }

  return res.json();
}

// ---- Recipes ----
export async function listRecipes() {
  return request("/recipes");
}

export async function getRecipe(id) {
  return request(`/recipes/${id}`);
}

export async function createRecipe(recipe) {
  return request("/recipes", {
    method: "POST",
    body: JSON.stringify(recipe),
  });
}

// ---- Cook Sessions ----
export async function startCook(recipeId) {
  return request(`/cook/${recipeId}`, { method: "POST" });
}

export async function getSession(sessionId) {
  return request(`/cook/${sessionId}`);
}

export async function abortCook(sessionId) {
  return request(`/cook/${sessionId}`, { method: "DELETE" });
}

export async function pauseCook(sessionId) {
  return request(`/cook/${sessionId}/pause`, { method: "POST" });
}

export async function resumeCook(sessionId) {
  return request(`/cook/${sessionId}/resume`, { method: "POST" });
}

// ---- Inventory ----
export async function getInventory() {
  return request("/inventory");
}

export async function updateInventory(ingredient, quantity_available) {
  return request("/inventory", {
    method: "PATCH",
    body: JSON.stringify({ ingredient, quantity_available }),
  });
}

// ---- Health ----
export async function getHealth() {
  return request("/health");
}

// ---- WebSocket ----
export function connectCookWS(sessionId, onMessage) {
  const wsBase = API_BASE.replace(/^http/, "ws");
  const ws = new WebSocket(`${wsBase}/cook/${sessionId}/events`);

  ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    onMessage(data);
  };

  ws.onopen = () => {
    // Send a ping to keep the connection alive
    const keepAlive = setInterval(() => {
      if (ws.readyState === WebSocket.OPEN) ws.send("ping");
      else clearInterval(keepAlive);
    }, 15000);
  };

  return ws;
}
