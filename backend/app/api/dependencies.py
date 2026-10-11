"""FastAPI dependency providers."""

from __future__ import annotations

from fastapi import Request

from app.chat.manager import ConversationManager
from app.services.ai_service import AIService
from app.services.analysis_service import AnalysisService
from app.services.graph_service import GraphService
from app.services.query_service import QueryService
from app.services.source_service import SourceService


def get_analysis_service(request: Request) -> AnalysisService:
    return request.app.state.analysis_service


def get_graph_service(request: Request) -> GraphService:
    return request.app.state.graph_service


def get_query_service(request: Request) -> QueryService:
    return request.app.state.query_service


def get_ai_service(request: Request) -> AIService:
    return request.app.state.ai_service


def get_chat_manager(request: Request) -> ConversationManager:
    return request.app.state.chat_manager


def get_source_service(request: Request) -> SourceService:
    return request.app.state.source_service
