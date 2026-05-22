"""Store SQLModel pour les recettes — persistance Postgres.

Signatures publiques inchangées (list_recipes, get_recipe, create_recipe,
delete_recipe) : routes/recipes.py, routes/chat.py et les tests n'ont pas
besoin d'être modifiés.
"""
import os

from sqlalchemy import JSON
from sqlmodel import Field, Session, SQLModel, create_engine, select


class RecipeCreate(SQLModel):
    """Modèle d'entrée pour POST /recipes (pas de table, pas d'id)."""
    name: str
    ingredients: list[str]


class Recipe(SQLModel, table=True):
    """Modèle table — c'est lui qui définit la structure SQL.

    `ingredients` est stocké dans une colonne JSON (JSONB sous Postgres,
    TEXT JSON sous SQLite pour les tests). On ne fait pas de recherche
    cross-recette par ingrédient, donc pas besoin de table séparée.
    """
    id: int | None = Field(default=None, primary_key=True)
    name: str
    ingredients: list[str] = Field(sa_type=JSON)


# Engine SQLAlchemy : un pool de connexions vers la DB pointée par DATABASE_URL.
# `echo=False` : pas de log des requêtes SQL (passer à True pour debug).
engine = create_engine(os.environ["DATABASE_URL"], echo=False)


def list_recipes() -> list[Recipe]:
    with Session(engine) as session:
        return list(session.exec(select(Recipe)).all())


def get_recipe(recipe_id: int) -> Recipe | None:
    with Session(engine) as session:
        return session.get(Recipe, recipe_id)


def create_recipe(data: RecipeCreate) -> Recipe:
    with Session(engine) as session:
        recipe = Recipe(name=data.name, ingredients=data.ingredients)
        session.add(recipe)
        session.commit()
        session.refresh(recipe)  # recharge l'id auto-généré par la DB
        return recipe


def delete_recipe(recipe_id: int) -> bool:
    with Session(engine) as session:
        recipe = session.get(Recipe, recipe_id)
        if recipe is None:
            return False
        session.delete(recipe)
        session.commit()
        return True
