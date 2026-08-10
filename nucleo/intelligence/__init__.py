"""
nucleo/intelligence/__init__.py — Enrutador de inteligencia y compuertas semánticas de JARVIS.
"""

from __future__ import annotations

from nucleo.intelligence.types import RouteType, IntelligenceRouteResult
from nucleo.intelligence.self_model import SelfModel, self_model
from nucleo.intelligence.social_engine import SocialResponseEngine, social_engine
from nucleo.intelligence.router import IntelligenceRouter, intelligence_router
from nucleo.intelligence.personality import PersonalityProfile, default_personality
from nucleo.intelligence.response_composer import ResponseComposer, response_composer, ComposedResponse

__all__ = [
    "RouteType",
    "IntelligenceRouteResult",
    "SelfModel",
    "self_model",
    "SocialResponseEngine",
    "social_engine",
    "IntelligenceRouter",
    "intelligence_router",
    "PersonalityProfile",
    "default_personality",
    "ResponseComposer",
    "response_composer",
    "ComposedResponse",
]
