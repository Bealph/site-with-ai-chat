"""Point d'entrée FastAPI — assemble les routes, configure CORS et initialise la DB."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session, SQLModel, select

from app.routes import chat, health, recipes
from app.store import Recipe, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Au démarrage : crée les tables si besoin, puis seed UNIQUEMENT si la
    # table est vide (sinon on ré-insérerait les recettes par défaut à chaque
    # redémarrage du backend par-dessus celles déjà persistées).
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        already_seeded = session.exec(select(Recipe)).first() is not None
        if not already_seeded:
            session.add(Recipe(
                name="Tarte aux pommes",
                ingredients=["pommes", "pâte brisée", "sucre", "cannelle"],
            ))
            session.add(Recipe(
                name="Quiche lorraine",
                ingredients=["pâte brisée", "lardons", "œufs", "crème fraîche"],
            ))
            session.commit()
    yield


app = FastAPI(title="Carnet de recettes — API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(recipes.router)
app.include_router(chat.router)
