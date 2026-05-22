# Site with AI chat

Mini-application "Carnet de recettes" :
- **Backend** FastAPI (Python) avec une API REST pour gérer des recettes
- **Base de données** PostgreSQL 17 (via Docker, données persistées dans un volume nommé)
- **Frontend** Next.js 15 (TypeScript) qui consomme l'API
- **Chat IA** : un endpoint `/chat` côté backend que **vous devez implémenter** (LangChain + Azure AI Inference, déploiement **Kimi-K2.6**)

Les consignes pédagogiques détaillées te sont remises séparément par ton formateur.

## Prérequis

- Docker et Docker Compose installés
- Un accès au déploiement Azure AI Foundry (endpoint + clé + nom du modèle), fourni par votre formateur

## Lancement

```bash
# 1. Configurer les variables Azure
cp .env.example .env
# édite .env et renseigne les trois variables AZURE_*
# (endpoint et clé visibles dans Azure AI Foundry → ton projet → Models + endpoints → Kimi-K2.6)

# 2. Démarrer
make up
# (équivalent à : docker compose up --build)
```

Ouvre ensuite :
- Backend (Swagger UI) : <http://localhost:8000/docs>
- Frontend : <http://localhost:3000>

## Vérification rapide

```bash
curl http://localhost:8000/health
# {"status":"ok"}

curl http://localhost:8000/recipes
# Renvoie la liste des recettes pré-remplies

curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Bonjour", "session_id": "demo"}'
# {"reply":"Bonjour ! ..."}
```

Le frontend affiche les recettes à gauche et un panneau de chat à droite. Le chat répond actuellement avec un placeholder — **votre travail est d'y brancher un vrai agent LangChain**.

## Persistance

Les recettes vivent dans un **PostgreSQL 17** lancé par Docker Compose (service `db`). Les données sont stockées dans un **volume nommé `pgdata`**, donc :

- `make down` → DB stoppée mais données conservées.
- `make up` → DB redémarrée avec toutes les recettes intactes.
- `make clean` (= `docker compose down -v`) → ⚠️ supprime le volume et toutes les recettes.

Au premier démarrage, le lifespan FastAPI ([backend/app/main.py](backend/app/main.py)) crée les tables (`SQLModel.metadata.create_all`) puis insère deux recettes par défaut **uniquement si la table est vide** — pas de doublons sur les redémarrages suivants.

Côté code, l'accès est fait via **SQLModel** (mêmes classes pour l'API Pydantic et la table SQL) dans [backend/app/store.py](backend/app/store.py). La liste `ingredients` est stockée dans une colonne **JSON** (JSONB sous Postgres, TEXT JSON sous SQLite pour les tests). Le backend attend que Postgres soit `service_healthy` (via `pg_isready`) avant de démarrer — pas de race au boot.

Les tests ([backend/tests/conftest.py](backend/tests/conftest.py)) basculent automatiquement sur **SQLite en fichier temporaire** (`/tmp/test_recipes.db`), tables recréées entre chaque test. Pas besoin d'avoir Postgres up pour faire `make test`.

Inspecter la DB directement :

```bash
docker compose exec db psql -U recipes -d recipes
# puis : \dt    # liste les tables
#         SELECT * FROM recipe;
```

## Comment fonctionne le chat

Cette section décrit l'implémentation de référence présente dans [backend/app/routes/chat.py](backend/app/routes/chat.py). Si tu reprends le projet à froid, c'est par là qu'il faut commencer.

### Vue d'ensemble

Le chat est un **agent LangChain** : un LLM (Kimi-K2.6 servi par Azure AI Inference) à qui on a donné trois outils Python pour manipuler la liste de recettes. À chaque message utilisateur, l'agent décide tout seul s'il répond directement ou s'il appelle un ou plusieurs outils avant de répondre. Une couche de mémoire conversationnelle garde l'historique par `session_id` pour que l'agent comprenne « ajoute-en une autre » après « ajoute une tarte aux fraises ».

### Les briques

| Brique | Rôle |
|---|---|
| `AzureAIChatCompletionsModel` ([chat.py:42-46](backend/app/routes/chat.py#L42-L46)) | Le LLM Kimi-K2.6, vu par LangChain comme un `BaseChatModel` standard. |
| `ChatPromptTemplate` ([chat.py:55-66](backend/app/routes/chat.py#L55-L66)) | Structure des messages envoyés au modèle : `system` → `history` → `human` → `agent_scratchpad`. |
| `@tool` × 3 ([chat.py:73-92](backend/app/routes/chat.py#L73-L92)) | Trois fonctions Python exposées au LLM. Voir tableau ci-dessous. |
| `create_tool_calling_agent` ([chat.py:97](backend/app/routes/chat.py#L97)) | Assemble LLM + outils + prompt en un agent capable de décider quel outil appeler. |
| `AgentExecutor` ([chat.py:103](backend/app/routes/chat.py#L103)) | Pilote la boucle « appel LLM → exécution outil → ré-injection du résultat » jusqu'à la réponse finale. |
| `RunnableWithMessageHistory` ([chat.py:133-138](backend/app/routes/chat.py#L133-L138)) | Enveloppe l'agent et charge/sauvegarde automatiquement l'historique avant et après chaque appel. |
| `_session_histories` ([chat.py:110](backend/app/routes/chat.py#L110)) | `dict[session_id, InMemoryChatMessageHistory]` — mémoire RAM, perdue au redémarrage. |

### Les trois outils

Les outils sont des fonctions Python décorées par `@tool`. **LangChain lit le nom, la signature typée et la docstring** pour les décrire au LLM — donc la docstring est ce que « voit » le modèle pour choisir l'outil.

| Outil | Signature | Effet sur le store |
|---|---|---|
| `list_recipes_tool` | `() -> list[dict]` | Lecture seule : renvoie toutes les recettes via [store.list_recipes()](backend/app/store.py#L23). |
| `create_recipe_tool` | `(name: str, ingredients: list[str]) -> dict` | Écriture : insère une nouvelle recette via [store.create_recipe()](backend/app/store.py#L31). |
| `delete_recipe_tool` | `(recipe_id: int) -> str` | Écriture : supprime par id via [store.delete_recipe()](backend/app/store.py#L38). |

Le store ([backend/app/store.py](backend/app/store.py)) est un simple `dict` en mémoire — pas de base de données, tout repart de zéro à chaque redémarrage du backend.

### Flux de données d'un message

```
┌────────────────────┐                     ┌──────────────────────┐
│   Frontend         │  POST /chat         │   FastAPI            │
│   ChatPanel.tsx    │ ──────────────────► │   routes/chat.py     │
│                    │  { message,         │                      │
│  session_id =      │    session_id }     │                      │
│  useRef(uuid)      │                     │                      │
└────────────────────┘                     └──────────┬───────────┘
        ▲                                             │
        │  { reply }                                  │ invoke()
        │                                             ▼
        │                              ┌────────────────────────────┐
        │                              │ RunnableWithMessageHistory │
        │                              │   1. charge l'historique   │
        │                              │      du session_id         │
        │                              │   2. appelle l'agent       │
        │                              │   3. ajoute (Human, AI) à  │
        │                              │      l'historique          │
        │                              └─────────────┬──────────────┘
        │                                            │
        │                                            ▼
        │                              ┌────────────────────────────┐
        │                              │ AgentExecutor (boucle)     │
        │                              │                            │
        │                              │   ┌──────────────────────┐ │
        │                              │   │ LLM (Kimi-K2.6)      │ │     ┌─────────────┐
        │                              │   │ ↳ réponse OU         │◄┼────►│ Azure AI    │
        │                              │   │   "appelle outil X"  │ │     │ Inference   │
        │                              │   └──────────┬───────────┘ │     └─────────────┘
        │                              │              │             │
        │                              │     ┌────────┴────────┐    │
        │                              │     │ outil appelé ?  │    │
        │                              │     └────────┬────────┘    │
        │                              │      oui     │    non      │
        │                              │              ▼             │
        │                              │   ┌──────────────────┐     │     ┌─────────────┐
        │                              │   │ list/create/     │◄────┼────►│ store.py    │
        │                              │   │ delete_recipe_   │     │     │ (dict RAM)  │
        │                              │   │ tool             │     │     └─────────────┘
        │                              │   └────────┬─────────┘     │
        │                              │            │ résultat      │
        │                              │            └──► reboucle   │
        │                              │                            │
        │                              │   sinon → réponse finale   │
        │                              └─────────────┬──────────────┘
        │                                            │
        └────────────────────────────────────────────┘
                          reply (str)
```

Concrètement, pour un message comme « Ajoute une tarte aux fraises avec fraises, pâte et sucre » :

1. Le **frontend** ([ChatPanel.tsx:17](frontend/components/ChatPanel.tsx#L17)) génère un `session_id` (UUID) au montage du composant et le renvoie à chaque appel. Recharger la page = nouvelle session = mémoire repartie de zéro.
2. `POST /chat` arrive sur [chat()](backend/app/routes/chat.py#L142) avec `{ message, session_id }`.
3. `RunnableWithMessageHistory` lit l'historique de `session_id` via [get_session_history()](backend/app/routes/chat.py#L113) et l'injecte dans le placeholder `history` du prompt.
4. `AgentExecutor` envoie le prompt complet (system + history + nouveau message) au LLM.
5. Le LLM répond « appelle `create_recipe_tool(name="Tarte aux fraises", ingredients=[…])` ». `AgentExecutor` exécute la fonction Python correspondante, qui modifie le store.
6. Le résultat de l'outil est ré-injecté dans une nouvelle requête LLM. Cette fois le LLM produit une réponse en langage naturel (« C'est ajouté ! »).
7. `RunnableWithMessageHistory` ajoute le couple `(HumanMessage, AIMessage)` à l'historique de la session.
8. Le frontend reçoit `{ reply }`, l'affiche, et appelle `onMutation?.()` pour rafraîchir la liste de recettes côté UI.

### Limites connues

- **Mémoire en RAM** : tout l'historique vit dans `_session_histories` du process uvicorn. Redémarrer le backend = tout perdre. Multi-workers uvicorn = chaque worker a son propre dict (sessions « disparaissent » selon le routage). Pour un vrai produit : Redis ou base SQL.
- **Pas d'authentification** : n'importe quel `session_id` est accepté. C'est volontaire pour le TP, pas pour la prod.
- **Les recettes** sont désormais persistées dans Postgres (volume `pgdata`). Seul `make clean` les efface. Cf. [store.py](backend/app/store.py) et la section [Persistance](#persistance) ci-dessous.

## Structure

```
.
├── docker-compose.yml       # Orchestration db + backend + frontend
├── Makefile                 # Raccourcis make up/down/logs/test
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py          # FastAPI app + CORS + lifespan (create_all + seed)
│   │   ├── store.py         # Modèles SQLModel + CRUD sur Postgres
│   │   └── routes/
│   │       ├── health.py
│   │       ├── recipes.py   # ✅ déjà implémenté
│   │       └── chat.py      # ⚠️  STUB — à implémenter
│   └── tests/
│       ├── conftest.py      # Bascule la DB sur SQLite éphémère pour les tests
│       └── test_recipes.py
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── app/                 # Pages Next.js (App Router)
    ├── components/          # RecipeList, ChatPanel
    └── lib/api.ts           # Client REST typé
```

## Commandes utiles

| Commande     | Effet                                            |
|--------------|--------------------------------------------------|
| `make up`    | Build + démarre tout (logs en avant-plan)        |
| `make down`  | Arrête les services                              |
| `make logs`  | Logs en continu                                  |
| `make test`  | Lance les tests pytest du backend                |
| `make clean` | Down + supprime les volumes                      |

## Ressources

- [FastAPI — premiers pas](https://fastapi.tiangolo.com/tutorial/first-steps/)
- [FastAPI — lifespan events](https://fastapi.tiangolo.com/advanced/events/#lifespan)
- [SQLModel — tutorial](https://sqlmodel.tiangolo.com/tutorial/)
- [LangChain — `create_agent`](https://docs.langchain.com/oss/python/langchain/agents)
- [`langchain-azure-ai` — chat models](https://python.langchain.com/docs/integrations/chat/azure_ai/)
- [Azure AI Foundry — Inference API](https://learn.microsoft.com/azure/ai-foundry/model-inference/)
- [Next.js App Router](https://nextjs.org/docs/app)
