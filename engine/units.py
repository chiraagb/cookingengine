"""
Unit normaliser — converts human-friendly units to canonical SI units.

A "packet" of Maggi is always 70 g. A "cup" is always 240 ml. The
conversion table is loaded from a YAML config so new ingredients /
units can be added without touching Python code.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


_DEFAULT_CONFIG = {
    # ---------- volume conversions to ml ----------
    "cup_to_ml": 240.0,
    "tbsp_to_ml": 15.0,
    "tsp_to_ml": 5.0,
    "litre_to_ml": 1000.0,
    "liter_to_ml": 1000.0,
    "l_to_ml": 1000.0,

    # ---------- mass conversions to g ----------
    "kg_to_g": 1000.0,
    "oz_to_g": 28.3495,
    "lb_to_g": 453.592,

    # ---------- special "packet" sizes in grams ----------
    "packet_sizes": {
        "maggi_noodles": 70.0,
        "maggi_masala": 6.5,
        "tea_bag": 2.0,
        "sugar_packet": 4.0,
        "default": 50.0,
    },

    # ---------- "piece" weights (average grams) ----------
    "piece_weights": {
        "egg": 50.0,
        "onion": 150.0,
        "tomato": 120.0,
        "potato": 170.0,
        "garlic_clove": 5.0,
        "green_chili": 4.0,
        "default": 100.0,
    },
}

# Canonical units
CANONICAL_VOLUME = "ml"
CANONICAL_MASS = "g"


class UnitNormaliser:
    """Convert human units to canonical SI units (ml / g)."""

    def __init__(self, config_path: str | Path | None = None):
        if config_path and os.path.exists(config_path):
            with open(config_path) as f:
                self._cfg: dict[str, Any] = yaml.safe_load(f)
        else:
            self._cfg = _DEFAULT_CONFIG

    # ---- public API ---------------------------------------------------------

    def normalise(
        self,
        ingredient: str,
        quantity: float,
        unit: str,
    ) -> tuple[float, str]:
        """Return *(canonical_quantity, canonical_unit)*."""
        unit_lower = unit.lower().strip()
        ingredient_lower = ingredient.lower().strip().replace(" ", "_")

        # Already canonical
        if unit_lower in ("ml", "g"):
            return quantity, unit_lower

        # Volume conversions → ml
        vol_key = f"{unit_lower}_to_ml"
        if vol_key in self._cfg:
            return quantity * self._cfg[vol_key], CANONICAL_VOLUME

        # Mass conversions → g
        mass_key = f"{unit_lower}_to_g"
        if mass_key in self._cfg:
            return quantity * self._cfg[mass_key], CANONICAL_MASS

        # Packets
        if unit_lower == "packet":
            sizes: dict[str, float] = self._cfg.get("packet_sizes", {})
            weight = sizes.get(ingredient_lower, sizes.get("default", 50.0))
            return quantity * weight, CANONICAL_MASS

        # Pieces
        if unit_lower == "piece":
            weights: dict[str, float] = self._cfg.get("piece_weights", {})
            weight = weights.get(ingredient_lower, weights.get("default", 100.0))
            return quantity * weight, CANONICAL_MASS

        # Unknown unit — return as-is with a warning suffix
        return quantity, unit_lower
