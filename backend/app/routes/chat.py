"""Endpoint de chat — agent LangChain avec mémoire conversationnelle.

Étape 1 : appel direct à Kimi-K2.6 via AzureAIChatCompletionsModel (fait).
Étape 2 : agent LangChain avec 3 outils branchés sur app/store.py (fait).
Étape 3 : mémoire conversationnelle par session (étape en cours).
"""
import os
from fastapi import APIRouter
from langchain_azure_ai.chat_models import AzureAIChatCompletionsModel
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain.agents import create_tool_calling_agent, AgentExecutor
from pydantic import BaseModel
from app.store import list_recipes, create_recipe, delete_recipe, RecipeCreate
from langchain_core.tools import tool

# RunnableWithMessageHistory : enveloppe un runnable (ici notre agent) pour
# charger/sauvegarder automatiquement l'historique avant et après chaque appel.
from langchain_core.runnables.history import RunnableWithMessageHistory

# InMemoryChatMessageHistory : stockage simple en RAM (un .messages: list[BaseMessage]).
# BaseChatMessageHistory : l'interface abstraite — utile pour le type hint.
from langchain_core.chat_history import BaseChatMessageHistory, InMemoryChatMessageHistory

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str
    # session_id : identifiant fourni par le front (UUID généré au montage du
    # composant Chat). C'est cette clé qui permet de retrouver l'historique
    # de la bonne conversation côté serveur.
    session_id: str


class ChatResponse(BaseModel):
    reply: str


# Le LLM lui-même : Kimi-K2.6 servi via Azure AI Inference.
# AzureAIChatCompletionsModel implémente l'interface BaseChatModel de LangChain,
# donc il est utilisable partout où LangChain attend un "chat model".
llm = AzureAIChatCompletionsModel(
    endpoint=os.environ["AZURE_AI_INFERENCE_ENDPOINT"],
    credential=os.environ["AZURE_AI_INFERENCE_API_KEY"],
    model=os.environ["AZURE_AI_INFERENCE_MODEL"],
)

# Le prompt template décrit la STRUCTURE des messages envoyés au LLM à chaque
# tour. L'ordre est important :
#   1. system          → persona + instructions (statique, jamais changé)
#   2. history         → tours passés (rempli par RunnableWithMessageHistory)
#   3. human {input}   → le NOUVEAU message de l'utilisateur (ce tour-ci)
#   4. agent_scratchpad → zone de travail interne de l'agent (appels d'outils
#                         + résultats), remplie automatiquement par AgentExecutor
prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        "Tu es un assistant culinaire qui aide à gérer une liste de recettes. "
        "Tu disposes de 3 outils : lister les recettes, en créer de nouvelles, et en supprimer. "
        "Utilise systématiquement ces outils plutôt que d'inventer une réponse "
        "quand l'utilisateur parle de recettes.",
    ),
    MessagesPlaceholder("history"),
    ("human", "{input}"),
    MessagesPlaceholder("agent_scratchpad"),
])


# Les 3 outils exposés au LLM. Le décorateur @tool transforme la fonction
# Python en "Tool" LangChain : LangChain lit le nom, la signature typée et la
# docstring pour les exposer au LLM. C'est la DOCSTRING qui sert de description
# vue par le modèle → elle doit être claire et orientée "à quoi sert l'outil".
@tool
def list_recipes_tool() -> list[dict]:
    """Retourne la liste des recettes actuelles."""
    return [r.model_dump() for r in list_recipes()]

@tool
def create_recipe_tool(name: str, ingredients: list[str]) -> dict:
    """Crée une nouvelle recette à partir d'un nom et d'une liste d'ingrédients."""
    recipe = create_recipe(RecipeCreate(name=name, ingredients=ingredients))
    return recipe.model_dump()

@tool
def delete_recipe_tool(recipe_id: int) -> str:
    """Supprime une recette par son identifiant numérique."""
    deleted = delete_recipe(recipe_id)
    if deleted:
        return f"Recette {recipe_id} supprimée."
    return f"Aucune recette avec l'id {recipe_id}."

tools = [list_recipes_tool, create_recipe_tool, delete_recipe_tool]

# create_tool_calling_agent assemble : LLM + outils + prompt → un agent qui
# décide quel outil appeler (et avec quels arguments) en s'appuyant sur le
# mode "tool calling" natif du modèle.
agent = create_tool_calling_agent(llm, tools, prompt)

# AgentExecutor pilote la boucle : appel LLM → si le LLM demande un outil,
# exécution de l'outil → ré-injection du résultat → nouvel appel LLM, etc.
# jusqu'à ce que le LLM produise une réponse finale sans nouvel appel d'outil.
# verbose=True affiche cette trace dans les logs uvicorn (utile pour debug).
executor = AgentExecutor(agent=agent, tools=tools, verbose=True)

# Stockage des historiques par session_id. Un dict module-level : tant que
# le process uvicorn tourne, les historiques vivent. Limites de ce choix :
#   - perdu au redémarrage du backend
#   - ne fonctionne pas avec plusieurs workers uvicorn (chaque worker a son
#     propre dict). Pour un vrai produit : Redis, base SQL, etc.
_session_histories: dict[str, BaseChatMessageHistory] = {}


def get_session_history(session_id: str) -> BaseChatMessageHistory:
    """Callback appelé par RunnableWithMessageHistory à chaque invocation.

    Doit retourner UN objet historique pour le session_id donné. Si la session
    n'existe pas encore (premier message), on crée un historique vide.
    """
    if session_id not in _session_histories:
        _session_histories[session_id] = InMemoryChatMessageHistory()
    return _session_histories[session_id]


# Wrapper qui ajoute la mémoire à l'agent :
#   - avant l'appel : charge l'historique via get_session_history(session_id)
#                     et l'injecte dans la variable "history" du prompt.
#   - après l'appel : ajoute (HumanMessage(input), AIMessage(output)) à
#                     l'historique de la session.
# input_messages_key   = "input"   → la clé du nouveau message dans le dict
#                                    passé à invoke()
# history_messages_key = "history" → le nom du MessagesPlaceholder dans le
#                                    prompt où injecter l'historique
executor_with_history = RunnableWithMessageHistory(
    executor,
    get_session_history,
    input_messages_key="input",
    history_messages_key="history",
)


@router.post("", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    # Le session_id est passé via `config.configurable` (et non dans le dict
    # d'inputs), c'est la convention de RunnableWithMessageHistory : LangChain
    # le lit pour appeler get_session_history(request.session_id).
    result = executor_with_history.invoke(
        {"input": request.message},
        config={"configurable": {"session_id": request.session_id}},
    )
    return ChatResponse(reply=result["output"])
