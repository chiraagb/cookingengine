# Cooking Engine MVP

A software-first automated cooking engine designed to execute recipe logic in a hardware-agnostic way.

## Overview

This project implements an execution engine that can run parameterized recipes step-by-step. Instead of tying logic directly to physical pins, it uses an `ActuatorInterface` and `SensorInterface`. Right now, these are implemented via a robust **SimPy virtual hardware** simulation layer. This allows testing fault injection, complex recipe DAGs, pause/resume/abort mechanisms, and edge case scenarios without needing physical hardware.

## Architecture

* **Engine Core (`engine/`)**: The execution brain. Parses JSON recipes, validates them, resolves step dependencies into a Directed Acyclic Graph (DAG), normalizes human-readable units, evaluates physical conditions (e.g., waiting for a rolling boil), and dispatches step events.
* **Simulation (`simulation/`)**: Full physical simulation. Configurable heater ramp rates, pump overshoot/stuck faults, jammed stirrers.
* **API (`api/`)**: FastAPI wrapper over the engine. Provides REST endpoints for triggering cooks, and a WebSocket stream of execution events.
* **Dashboard (`dashboard/`)**: Next.js (React) front-end. Displays live cook progress with realtime sensor gauges, handles inventory stock, and logs past cook sessions.
* **Infrastructure (`infra/`)**: Docker setup for spinning up the full stack including Prometheus (metrics) and Grafana (dashboards).

## Quick Start

### 1. Run the Local Stack via Docker
```bash
docker-compose up --build
```
This starts:
- Engine API (`:8000`)
- Dashboard (`:3000`)
- Redis (`:6379`)
- Prometheus (`:9090`)
- Grafana (`:3001` - password: `cookengine`)

### 2. Local Python Development (Without Docker)
```bash
# Install dependencies
uv sync

# Run the API
uv run uvicorn api.main:app --reload

# Run Dashboard
cd dashboard && npm run dev
```

### 3. Run the Tests
```bash
uv run pytest tests/ -v
```

## Adding New Recipes
Recipes live in the `recipes/` directory as JSON files. When a new recipe is dropped, the Engine validates it automatically. Every recipe must pass the regression suite. No undocumented schema overrides are allowed.
