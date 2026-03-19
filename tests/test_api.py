"""
Integration tests for the FastAPI server.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from api.main import app, _loader, RECIPE_DIR
from engine.loader import RecipeLoader


@pytest.fixture(autouse=True)
def _setup_loader():
    """Manually initialise the recipe loader (lifespan doesn't run in tests)."""
    import api.main as api_mod
    api_mod._loader = RecipeLoader(RECIPE_DIR)
    api_mod._loader.load_all()
    yield
    api_mod._loader = None


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestHealth:
    @pytest.mark.asyncio
    async def test_health(self, client):
        r = await client.get("/health")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ok"
        assert "recipes_loaded" in data


class TestRecipes:
    @pytest.mark.asyncio
    async def test_list_recipes(self, client):
        r = await client.get("/recipes")
        assert r.status_code == 200
        recipes = r.json()
        assert isinstance(recipes, list)
        assert len(recipes) >= 2

    @pytest.mark.asyncio
    async def test_get_recipe(self, client):
        r = await client.get("/recipes/maggi_classic")
        assert r.status_code == 200
        data = r.json()
        assert data["name"] == "Maggi Noodles (Classic)"

    @pytest.mark.asyncio
    async def test_get_recipe_not_found(self, client):
        r = await client.get("/recipes/nonexistent")
        assert r.status_code == 404

    @pytest.mark.asyncio
    async def test_create_recipe(self, client):
        recipe = {
            "name": "Test Recipe API",
            "ingredients": [{"name": "water", "quantity": 100, "unit": "ml"}],
            "steps": [
                {"action": "add", "ingredient": "water", "quantity": 100},
                {"action": "stop"},
            ],
        }
        r = await client.post("/recipes", json=recipe)
        assert r.status_code == 201
        data = r.json()
        assert data["name"] == "Test Recipe API"


class TestInventory:
    @pytest.mark.asyncio
    async def test_get_inventory(self, client):
        r = await client.get("/inventory")
        assert r.status_code == 200
        inv = r.json()
        assert isinstance(inv, list)
        assert len(inv) > 0

    @pytest.mark.asyncio
    async def test_update_inventory(self, client):
        r = await client.patch(
            "/inventory",
            json={"ingredient": "water", "quantity_available": 9999},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["quantity_available"] == 9999


class TestCook:
    @pytest.mark.asyncio
    async def test_start_cook(self, client):
        r = await client.post("/cook/maggi_classic")
        assert r.status_code == 200
        data = r.json()
        assert "session_id" in data
        assert data["status"] == "queued"

    @pytest.mark.asyncio
    async def test_cook_not_found(self, client):
        r = await client.post("/cook/nonexistent_recipe")
        assert r.status_code == 404
