"""
Recipe loader — loads and validates recipe JSON files from disk.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from engine.dag import validate_recipe
from engine.models import Recipe

logger = logging.getLogger(__name__)


class RecipeLoadError(Exception):
    """Raised when a recipe file cannot be loaded."""


class RecipeLoader:
    """Load recipes from a directory of JSON files."""

    def __init__(self, recipe_dir: str | Path):
        self._dir = Path(recipe_dir)
        self._recipes: dict[str, Recipe] = {}

    def load_all(self) -> dict[str, Recipe]:
        """Load every .json file in the recipe directory."""
        if not self._dir.exists():
            raise RecipeLoadError(f"Recipe directory not found: {self._dir}")

        for path in sorted(self._dir.glob("*.json")):
            try:
                recipe = self.load_file(path)
                self._recipes[recipe.id] = recipe
                logger.info("Loaded recipe: %s (%s)", recipe.name, recipe.id)
            except Exception as exc:
                logger.error("Failed to load %s: %s", path.name, exc)
                raise RecipeLoadError(f"Error in {path.name}: {exc}") from exc

        return self._recipes

    def load_file(self, path: Path) -> Recipe:
        """Load and validate a single recipe file."""
        with open(path) as f:
            data = json.load(f)

        recipe = Recipe(**data)
        warnings = validate_recipe(recipe)
        for w in warnings:
            logger.warning("[%s] %s", path.name, w)

        return recipe

    def get(self, recipe_id: str) -> Recipe | None:
        return self._recipes.get(recipe_id)

    def list_all(self) -> list[Recipe]:
        return list(self._recipes.values())

    def add(self, recipe: Recipe) -> Recipe:
        """Add a recipe to the in-memory store."""
        warnings = validate_recipe(recipe)
        self._recipes[recipe.id] = recipe
        return recipe
