"""Configuration pytest : utilise SQLite (fichier dans /tmp) pour les tests.

IMPORTANT : on positionne DATABASE_URL AVANT tout import de `app.*` parce que
store.py lit cette variable au moment de l'import (création de l'engine).
"""
import os
import tempfile

# Fichier SQLite dans /tmp du conteneur → pas mappé sur l'hôte, pas besoin
# de gitignore. Reset complet entre runs via la fixture `client` ci-dessous.
_TEST_DB = os.path.join(tempfile.gettempdir(), "test_recipes.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB}"

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from app.main import app
from app.store import engine


@pytest.fixture
def client():
    # Tables fraîches avant chaque test ; le `with TestClient(app)` déclenche
    # le lifespan FastAPI qui (re)crée les tables et les seede.
    SQLModel.metadata.drop_all(engine)
    with TestClient(app) as c:
        yield c
    SQLModel.metadata.drop_all(engine)
