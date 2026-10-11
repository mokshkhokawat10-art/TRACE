"""Top-level API router. All routes are mounted under ``/api``."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import ai, analysis, chat, graph, health, query, source

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(analysis.router)
api_router.include_router(graph.router)
api_router.include_router(query.router)
api_router.include_router(ai.router)
api_router.include_router(chat.router)
api_router.include_router(source.router)
