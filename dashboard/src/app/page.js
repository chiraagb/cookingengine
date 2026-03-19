"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import {
  listRecipes,
  startCook,
  getSession,
  abortCook,
  pauseCook,
  resumeCook,
  getInventory,
  updateInventory,
  getHealth,
  connectCookWS,
} from "./api";

// ============================================================
// MAIN APP
// ============================================================
export default function Dashboard() {
  const [view, setView] = useState("cook");
  const [recipes, setRecipes] = useState([]);
  const [inventory, setInventory] = useState([]);
  const [health, setHealth] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [activeCook, setActiveCook] = useState(null);
  const [cookEvents, setCookEvents] = useState([]);
  const [toasts, setToasts] = useState([]);
  const [loading, setLoading] = useState(true);
  const wsRef = useRef(null);
  const pollRef = useRef(null);

  const addToast = useCallback((message, type = "info") => {
    const id = Date.now();
    setToasts((t) => [...t, { id, message, type }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4000);
  }, []);

  // ---- Fetch initial data ----
  useEffect(() => {
    async function load() {
      try {
        const [r, inv, h] = await Promise.all([
          listRecipes(),
          getInventory(),
          getHealth(),
        ]);
        setRecipes(r);
        setInventory(inv);
        setHealth(h);
      } catch (err) {
        console.error(err);
        addToast("Failed to connect to engine API", "error");
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [addToast]);

  // ---- Start a cook ----
  const handleStartCook = async (recipeId) => {
    try {
      const res = await startCook(recipeId);
      addToast(`Started cooking: ${res.message}`, "success");
      setActiveCook({
        sessionId: res.session_id,
        recipeId,
        recipe: recipes.find((r) => r.id === recipeId),
        status: "running",
        currentStep: 0,
        events: [],
      });
      setCookEvents([]);
      setView("cook");

      // Connect WebSocket
      if (wsRef.current) wsRef.current.close();
      wsRef.current = connectCookWS(res.session_id, (event) => {
        setCookEvents((prev) => [...prev, event]);
        if (event.event === "step_started") {
          setActiveCook((prev) =>
            prev ? { ...prev, currentStep: event.step_index } : prev
          );
        }
        if (event.event === "cook_completed") {
          setActiveCook((prev) =>
            prev ? { ...prev, status: "done" } : prev
          );
          addToast("Cook completed successfully! 🎉", "success");
        }
        if (event.event === "cook_error") {
          setActiveCook((prev) =>
            prev ? { ...prev, status: "error" } : prev
          );
          addToast(`Cook error: ${event.detail?.error}`, "error");
        }
      });

      // Poll session for state (backup)
      if (pollRef.current) clearInterval(pollRef.current);
      pollRef.current = setInterval(async () => {
        try {
          const s = await getSession(res.session_id);
          setActiveCook((prev) => {
            if (!prev) return prev;
            return {
              ...prev,
              status: s.status,
              currentStep: s.current_step_index,
              session: s,
            };
          });
          if (s.status === "done" || s.status === "error" || s.status === "aborted") {
            clearInterval(pollRef.current);
            setSessions((prev) => [s, ...prev]);
          }
        } catch {
          // ignore transient errors
        }
      }, 2000);
    } catch (err) {
      addToast(`Failed to start cook: ${err.message}`, "error");
    }
  };

  const handlePause = async () => {
    if (!activeCook) return;
    await pauseCook(activeCook.sessionId);
    setActiveCook((p) => (p ? { ...p, status: "paused" } : p));
    addToast("Cook paused", "info");
  };

  const handleResume = async () => {
    if (!activeCook) return;
    await resumeCook(activeCook.sessionId);
    setActiveCook((p) => (p ? { ...p, status: "running" } : p));
    addToast("Cook resumed", "info");
  };

  const handleAbort = async () => {
    if (!activeCook) return;
    await abortCook(activeCook.sessionId);
    setActiveCook((p) => (p ? { ...p, status: "aborted" } : p));
    addToast("Cook aborted", "error");
    if (wsRef.current) wsRef.current.close();
    if (pollRef.current) clearInterval(pollRef.current);
  };

  const handleRestock = async (ingredient, qty) => {
    try {
      await updateInventory(ingredient, qty);
      const inv = await getInventory();
      setInventory(inv);
      addToast(`Restocked ${ingredient}`, "success");
    } catch (err) {
      addToast(`Restock failed: ${err.message}`, "error");
    }
  };

  return (
    <div className="app-layout">
      {/* Sidebar */}
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="sidebar-brand-icon">🍳</div>
          <div>
            <h1>Cook Engine</h1>
            <span>v0.1.0 • Simulation</span>
          </div>
        </div>

        <nav className="sidebar-nav">
          {[
            { id: "cook", icon: "🔥", label: "Live Cook" },
            { id: "recipes", icon: "📖", label: "Recipes" },
            { id: "inventory", icon: "📦", label: "Inventory" },
            { id: "history", icon: "📊", label: "Cook History" },
          ].map((item) => (
            <div
              key={item.id}
              className={`nav-link ${view === item.id ? "active" : ""}`}
              onClick={() => setView(item.id)}
            >
              <span className="nav-link-icon">{item.icon}</span>
              <span>{item.label}</span>
            </div>
          ))}
        </nav>

        <div className="sidebar-status">
          <h4>System Status</h4>
          <div className="status-row">
            <span className={`status-dot ${health ? "online" : "offline"}`} />
            Engine {health ? "Online" : "Offline"}
          </div>
          <div className="status-row">
            <span className={`status-dot ${recipes.length ? "online" : "offline"}`} />
            {recipes.length} Recipes
          </div>
          {activeCook && activeCook.status === "running" && (
            <div className="status-row">
              <span className="status-dot online" />
              Cooking…
            </div>
          )}
        </div>
      </aside>

      {/* Main */}
      <main className="main-content">
        {/* Toasts */}
        <div className="toast-container">
          {toasts.map((t) => (
            <div key={t.id} className={`toast ${t.type}`}>
              {t.message}
            </div>
          ))}
        </div>

        {loading ? (
          <div className="loading-state">
            <div className="spinner" />
            <p>Connecting to engine…</p>
          </div>
        ) : (
          <>
            {view === "cook" && (
              <CookView
                activeCook={activeCook}
                cookEvents={cookEvents}
                recipes={recipes}
                onStart={handleStartCook}
                onPause={handlePause}
                onResume={handleResume}
                onAbort={handleAbort}
              />
            )}
            {view === "recipes" && (
              <RecipesView recipes={recipes} onCook={handleStartCook} />
            )}
            {view === "inventory" && (
              <InventoryView inventory={inventory} onRestock={handleRestock} />
            )}
            {view === "history" && <HistoryView sessions={sessions} />}
          </>
        )}
      </main>
    </div>
  );
}

// ============================================================
// COOK VIEW
// ============================================================
function CookView({ activeCook, cookEvents, recipes, onStart, onPause, onResume, onAbort }) {
  if (!activeCook) {
    return (
      <>
        <div className="page-header">
          <h2>Live Cook</h2>
          <p>Select a recipe to begin cooking</p>
        </div>
        <div className="grid-3">
          {recipes.map((r) => (
            <div key={r.id} className="recipe-card" onClick={() => onStart(r.id)}>
              <div className="recipe-card-header">
                <h3>{r.name}</h3>
                {r.cuisine && <span className="recipe-card-cuisine">{r.cuisine}</span>}
              </div>
              <div className="recipe-card-meta">
                <span>⏱ {r.cook_time_minutes || "?"} min</span>
                <span>📋 {r.steps.length} steps</span>
                <span>🍽 {r.servings} serving{r.servings > 1 ? "s" : ""}</span>
              </div>
              <button className="btn btn-primary btn-sm" onClick={(e) => { e.stopPropagation(); onStart(r.id); }}>
                ▶ Start Cook
              </button>
            </div>
          ))}
        </div>
      </>
    );
  }

  const recipe = activeCook.recipe || recipes.find((r) => r.id === activeCook.recipeId);
  const steps = recipe?.steps || [];
  const totalSteps = steps.length;
  const current = activeCook.currentStep || 0;
  const progress = totalSteps > 0 ? ((current + 1) / totalSteps) * 100 : 0;
  const isDone = activeCook.status === "done";
  const isError = activeCook.status === "error";
  const isPaused = activeCook.status === "paused";

  // Simulated sensor data from events
  const lastTempEvent = [...cookEvents].reverse().find((e) => e.action === "heat");
  const simTemp = lastTempEvent ? 95 : 25 + current * 12;
  const simWeight = 50 + current * 40;

  return (
    <>
      <div className="page-header">
        <h2>
          {isDone ? "✅ " : isError ? "❌ " : isPaused ? "⏸ " : "🔥 "}
          {recipe?.name || "Cooking…"}
        </h2>
        <p>
          Session: {activeCook.sessionId} •{" "}
          <span className={`badge badge-${activeCook.status}`}>{activeCook.status}</span>
        </p>
      </div>

      {/* Stats row */}
      <div className="grid-4" style={{ marginBottom: 24 }}>
        <div className="stat-card">
          <div className="stat-icon cyan">🔥</div>
          <div className="stat-info">
            <h4>Status</h4>
            <div className="stat-value" style={{ fontSize: 20 }}>
              {activeCook.status.toUpperCase()}
            </div>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-icon green">📋</div>
          <div className="stat-info">
            <h4>Step</h4>
            <div className="stat-value">
              {current + 1}/{totalSteps}
            </div>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-icon amber">🌡</div>
          <div className="stat-info">
            <h4>Temperature</h4>
            <div className="stat-value">{Math.min(simTemp, 100)}°C</div>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-icon purple">⚖️</div>
          <div className="stat-info">
            <h4>Weight</h4>
            <div className="stat-value">{simWeight}g</div>
          </div>
        </div>
      </div>

      {/* Progress */}
      <div className="card" style={{ marginBottom: 24 }}>
        <div className="card-header">
          <h3>Progress</h3>
          <span style={{ fontSize: 14, color: "var(--text-muted)" }}>
            {Math.round(isDone ? 100 : progress)}%
          </span>
        </div>
        <div className="progress-track">
          <div
            className="progress-fill"
            style={{ width: `${isDone ? 100 : progress}%` }}
          />
        </div>
      </div>

      {/* Controls */}
      {!isDone && !isError && (
        <div style={{ display: "flex", gap: 12, marginBottom: 24 }}>
          {isPaused ? (
            <button className="btn btn-primary" onClick={onResume}>
              ▶ Resume
            </button>
          ) : (
            <button className="btn btn-secondary" onClick={onPause}>
              ⏸ Pause
            </button>
          )}
          <button className="btn btn-danger" onClick={onAbort}>
            ⏹ Abort
          </button>
        </div>
      )}

      {/* Gauges + Timeline side by side */}
      <div className="grid-2">
        {/* Gauges */}
        <div className="card">
          <div className="card-header">
            <h3>Sensors</h3>
          </div>
          <div style={{ display: "flex", justifyContent: "space-around" }}>
            <Gauge
              value={Math.min(simTemp, 100)}
              max={120}
              color="var(--accent-amber)"
              label="°C"
              title="Temperature"
            />
            <Gauge
              value={simWeight}
              max={800}
              color="var(--accent-cyan)"
              label="g"
              title="Weight"
            />
          </div>
        </div>

        {/* Step timeline */}
        <div className="card">
          <div className="card-header">
            <h3>Steps</h3>
          </div>
          <div
            className="step-timeline"
            style={{ maxHeight: 400, overflowY: "auto" }}
          >
            {steps.map((step, i) => {
              let cls = "";
              if (isDone || i < current) cls = "completed";
              else if (i === current && !isDone) cls = "active";

              return (
                <div key={i} className={`step-item ${cls}`}>
                  <div className="step-marker">
                    {cls === "completed" ? "✓" : i + 1}
                  </div>
                  <div className="step-content">
                    <h4>
                      {step.action.toUpperCase()}
                      {step.ingredient ? ` — ${step.ingredient}` : ""}
                    </h4>
                    <p>{step.description || formatStepDetail(step)}</p>
                    <div className="step-meta">
                      {step.target_temp && <span>🌡 {step.target_temp}°C</span>}
                      {step.duration && <span>⏱ {step.duration}s</span>}
                      {step.rpm && <span>🔄 {step.rpm} RPM</span>}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Event log */}
      <div className="card" style={{ marginTop: 24 }}>
        <div className="card-header">
          <h3>Event Log</h3>
          <span className="badge badge-running">{cookEvents.length} events</span>
        </div>
        <div className="table-wrapper" style={{ maxHeight: 250, overflowY: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Event</th>
                <th>Step</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {[...cookEvents].reverse().map((ev, i) => (
                <tr key={i}>
                  <td style={{ fontFamily: "monospace", fontSize: 12 }}>
                    {new Date(ev.timestamp).toLocaleTimeString()}
                  </td>
                  <td>
                    <span
                      className={`badge ${ev.event.includes("error") ? "badge-error" : ev.event.includes("completed") || ev.event.includes("done") ? "badge-done" : "badge-running"}`}
                    >
                      {ev.event}
                    </span>
                  </td>
                  <td>{ev.step_index ?? "—"}</td>
                  <td>{ev.action || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

// ============================================================
// RECIPES VIEW
// ============================================================
function RecipesView({ recipes, onCook }) {
  const [selectedRecipe, setSelectedRecipe] = useState(null);

  return (
    <>
      <div className="page-header">
        <h2>Recipe Library</h2>
        <p>{recipes.length} recipes loaded</p>
      </div>

      <div className="grid-3">
        {recipes.map((r) => (
          <div
            key={r.id}
            className="recipe-card"
            onClick={() => setSelectedRecipe(r)}
          >
            <div className="recipe-card-header">
              <h3>{r.name}</h3>
              {r.cuisine && (
                <span className="recipe-card-cuisine">{r.cuisine}</span>
              )}
            </div>
            <div className="recipe-card-meta">
              <span>⏱ {r.cook_time_minutes || "?"} min</span>
              <span>📋 {r.steps.length} steps</span>
              <span>🍽 {r.servings} serving{r.servings > 1 ? "s" : ""}</span>
            </div>
            <div className="recipe-card-ingredients">
              {r.ingredients.map((ing) => (
                <span key={ing.name} className="ingredient-chip">
                  {ing.name} ({ing.quantity} {ing.unit})
                </span>
              ))}
            </div>
            <div className="recipe-card-actions">
              <button
                className="btn btn-primary btn-sm"
                onClick={(e) => {
                  e.stopPropagation();
                  onCook(r.id);
                }}
              >
                ▶ Cook Now
              </button>
              <button
                className="btn btn-secondary btn-sm"
                onClick={(e) => {
                  e.stopPropagation();
                  setSelectedRecipe(r);
                }}
              >
                👁 Details
              </button>
            </div>
          </div>
        ))}
      </div>

      {selectedRecipe && (
        <div className="modal-overlay" onClick={() => setSelectedRecipe(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>{selectedRecipe.name}</h3>
            <p>
              {selectedRecipe.cuisine || "Global"} •{" "}
              {selectedRecipe.cook_time_minutes} min •{" "}
              {selectedRecipe.servings} serving
              {selectedRecipe.servings > 1 ? "s" : ""}
            </p>

            <h4 style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 8 }}>
              INGREDIENTS
            </h4>
            <div style={{ marginBottom: 20 }}>
              {selectedRecipe.ingredients.map((ing) => (
                <div
                  key={ing.name}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    padding: "6px 0",
                    borderBottom: "1px solid var(--border)",
                    fontSize: 14,
                  }}
                >
                  <span>{ing.name}</span>
                  <span style={{ color: "var(--text-muted)" }}>
                    {ing.quantity} {ing.unit}
                  </span>
                </div>
              ))}
            </div>

            <h4 style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 8 }}>
              STEPS ({selectedRecipe.steps.length})
            </h4>
            <div
              className="step-timeline"
              style={{ maxHeight: 300, overflowY: "auto" }}
            >
              {selectedRecipe.steps.map((step, i) => (
                <div key={i} className="step-item">
                  <div className="step-marker">{i + 1}</div>
                  <div className="step-content">
                    <h4>
                      {step.action.toUpperCase()}
                      {step.ingredient ? ` — ${step.ingredient}` : ""}
                    </h4>
                    <p>{step.description || formatStepDetail(step)}</p>
                  </div>
                </div>
              ))}
            </div>

            <div className="modal-actions" style={{ marginTop: 20 }}>
              <button
                className="btn btn-secondary"
                onClick={() => setSelectedRecipe(null)}
              >
                Close
              </button>
              <button
                className="btn btn-primary"
                onClick={() => {
                  setSelectedRecipe(null);
                  onCook(selectedRecipe.id);
                }}
              >
                ▶ Cook Now
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

// ============================================================
// INVENTORY VIEW
// ============================================================
function InventoryView({ inventory, onRestock }) {
  return (
    <>
      <div className="page-header">
        <h2>Inventory</h2>
        <p>Track ingredient stock levels</p>
      </div>

      <div className="grid-4" style={{ marginBottom: 28 }}>
        <div className="stat-card">
          <div className="stat-icon green">📦</div>
          <div className="stat-info">
            <h4>Total Items</h4>
            <div className="stat-value">{inventory.length}</div>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-icon cyan">✅</div>
          <div className="stat-info">
            <h4>Well Stocked</h4>
            <div className="stat-value">
              {inventory.filter((i) => i.quantity_available > i.low_stock_threshold * 2).length}
            </div>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-icon amber">⚠️</div>
          <div className="stat-info">
            <h4>Low Stock</h4>
            <div className="stat-value">
              {
                inventory.filter(
                  (i) =>
                    i.quantity_available <= i.low_stock_threshold * 2 &&
                    i.quantity_available > i.low_stock_threshold
                ).length
              }
            </div>
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-icon red">🚨</div>
          <div className="stat-info">
            <h4>Critical</h4>
            <div className="stat-value">
              {inventory.filter((i) => i.quantity_available <= i.low_stock_threshold).length}
            </div>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3>Stock Levels</h3>
        </div>
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>Ingredient</th>
                <th>Available</th>
                <th>Unit</th>
                <th>Level</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {inventory.map((item) => {
                const pct = Math.min(
                  (item.quantity_available / (item.low_stock_threshold * 5)) * 100,
                  100
                );
                const level =
                  pct > 60 ? "high" : pct > 30 ? "medium" : "low";
                return (
                  <tr key={item.ingredient}>
                    <td style={{ fontWeight: 500, color: "var(--text-primary)" }}>
                      {item.ingredient}
                    </td>
                    <td>{item.quantity_available}</td>
                    <td>{item.unit}</td>
                    <td style={{ width: 160 }}>
                      <div className="inventory-bar">
                        <div
                          className={`inventory-bar-fill ${level}`}
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </td>
                    <td>
                      <span
                        className={`badge ${level === "high" ? "badge-done" : level === "medium" ? "badge-queued" : "badge-error"}`}
                      >
                        {level === "high"
                          ? "Good"
                          : level === "medium"
                          ? "Low"
                          : "Critical"}
                      </span>
                    </td>
                    <td>
                      <button
                        className="btn btn-success btn-sm"
                        onClick={() =>
                          onRestock(item.ingredient, item.quantity_available + 500)
                        }
                      >
                        + Restock
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

// ============================================================
// HISTORY VIEW
// ============================================================
function HistoryView({ sessions }) {
  return (
    <>
      <div className="page-header">
        <h2>Cook History</h2>
        <p>Browse past cook sessions and error logs</p>
      </div>

      {sessions.length === 0 ? (
        <div className="empty-state">
          <div className="empty-state-icon">📊</div>
          <h3 style={{ color: "var(--text-secondary)", marginBottom: 8 }}>
            No cook history yet
          </h3>
          <p>Complete a cook session and it will appear here.</p>
        </div>
      ) : (
        <div className="card">
          <div className="table-wrapper">
            <table>
              <thead>
                <tr>
                  <th>Session</th>
                  <th>Recipe</th>
                  <th>Status</th>
                  <th>Started</th>
                  <th>Finished</th>
                  <th>Steps</th>
                </tr>
              </thead>
              <tbody>
                {sessions.map((s) => (
                  <tr key={s.session_id}>
                    <td style={{ fontFamily: "monospace", fontSize: 12 }}>
                      {s.session_id}
                    </td>
                    <td style={{ fontWeight: 500, color: "var(--text-primary)" }}>
                      {s.recipe_name}
                    </td>
                    <td>
                      <span
                        className={`badge badge-${s.status === "done" ? "done" : s.status === "error" ? "error" : "queued"}`}
                      >
                        {s.status}
                      </span>
                    </td>
                    <td>{s.started_at ? new Date(s.started_at).toLocaleString() : "—"}</td>
                    <td>{s.finished_at ? new Date(s.finished_at).toLocaleString() : "—"}</td>
                    <td>{s.step_logs?.length || 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  );
}

// ============================================================
// GAUGE COMPONENT
// ============================================================
function Gauge({ value, max, color, label, title }) {
  const radius = 48;
  const circumference = 2 * Math.PI * radius;
  const pct = Math.min(value / max, 1);
  const dashoffset = circumference * (1 - pct);

  return (
    <div className="gauge-container">
      <div className="gauge-ring">
        <svg viewBox="0 0 120 120">
          <circle className="gauge-bg" cx="60" cy="60" r={radius} />
          <circle
            className="gauge-value"
            cx="60"
            cy="60"
            r={radius}
            stroke={color}
            strokeDasharray={circumference}
            strokeDashoffset={dashoffset}
          />
        </svg>
        <div className="gauge-label">
          <div className="value" style={{ color }}>
            {Math.round(value)}
          </div>
          <div className="unit">{label}</div>
        </div>
      </div>
      <span className="gauge-title">{title}</span>
    </div>
  );
}

// ============================================================
// HELPERS
// ============================================================
function formatStepDetail(step) {
  const parts = [];
  if (step.quantity) parts.push(`${step.quantity} ${step.unit || ""}`);
  if (step.target_temp) parts.push(`${step.target_temp}°C`);
  if (step.duration) parts.push(`${step.duration}s`);
  if (step.rpm) parts.push(`${step.rpm} RPM`);
  if (step.condition) parts.push(`until ${step.condition}`);
  return parts.join(" • ") || step.action;
}
