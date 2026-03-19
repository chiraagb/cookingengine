"""
DAG builder — converts a flat list of recipe steps into a directed acyclic
graph and validates there are no cycles.

Each step becomes a node. Edges come from:
  1. Explicit ``depends_on`` fields in the step definition.
  2. Implicit sequential ordering (step *i* depends on step *i − 1*
     unless it has explicit dependencies).

If the graph has a cycle the builder raises ``RecipeValidationError``
with a clear message pointing to the offending steps.
"""

from __future__ import annotations

import networkx as nx

from engine.models import Recipe, Step


class RecipeValidationError(Exception):
    """Raised when a recipe fails structural validation."""


def build_dag(recipe: Recipe) -> nx.DiGraph:
    """Build a DAG from *recipe.steps* and validate it."""
    g = nx.DiGraph()

    for idx, step in enumerate(recipe.steps):
        g.add_node(idx, step=step)

    for idx, step in enumerate(recipe.steps):
        if step.depends_on:
            for dep in step.depends_on:
                if dep < 0 or dep >= len(recipe.steps):
                    raise RecipeValidationError(
                        f"Step {idx} depends on non-existent step {dep}"
                    )
                if dep == idx:
                    raise RecipeValidationError(
                        f"Step {idx} cannot depend on itself"
                    )
                g.add_edge(dep, idx)
        elif idx > 0:
            # Default: sequential dependency on previous step
            g.add_edge(idx - 1, idx)

    if not nx.is_directed_acyclic_graph(g):
        cycles = list(nx.simple_cycles(g))
        cycle_desc = ", ".join(
            " → ".join(str(n) for n in c) for c in cycles[:5]
        )
        raise RecipeValidationError(
            f"Recipe '{recipe.name}' contains circular dependencies: {cycle_desc}"
        )

    return g


def validate_recipe(recipe: Recipe) -> list[str]:
    """Run all structural validations on *recipe*. Return list of warnings."""
    warnings: list[str] = []

    # Check that ADD steps reference ingredients in the ingredient list
    ingredient_names = {ing.name.lower() for ing in recipe.ingredients}
    for idx, step in enumerate(recipe.steps):
        if step.action.value == "add" and step.ingredient:
            if step.ingredient.lower() not in ingredient_names:
                warnings.append(
                    f"Step {idx}: ingredient '{step.ingredient}' "
                    f"not found in ingredient list"
                )

    # Check that HEAT steps have target_temp
    for idx, step in enumerate(recipe.steps):
        if step.action.value == "heat" and step.target_temp is None:
            warnings.append(f"Step {idx}: HEAT action has no target_temp")

    # Check STIR steps have RPM
    for idx, step in enumerate(recipe.steps):
        if step.action.value == "stir" and step.rpm is None:
            warnings.append(f"Step {idx}: STIR action has no rpm")

    # Check WAIT / WAIT_CONDITION have duration or condition
    for idx, step in enumerate(recipe.steps):
        if step.action.value == "wait" and step.duration is None:
            warnings.append(f"Step {idx}: WAIT action has no duration")
        if step.action.value == "wait_condition" and step.condition is None:
            warnings.append(f"Step {idx}: WAIT_CONDITION has no condition")

    # Build the DAG — this throws on cycle
    build_dag(recipe)

    return warnings
