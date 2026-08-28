from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from app.api.errors import register_exception_handlers
from app.api.v1 import chat as chat_api
from app.api.v1 import execute as execute_api
from app.api.v1 import health as health_api
from app.api.v1 import route as route_api
from app.config import get_settings
from app.conversation.controller import ConversationController
from app.conversation.chat import ChatService
from app.llm.client import LLMClient
from app.runtime.registry import SkillRegistry
from app.runtime.service import RuntimeService
from app.runtime.session import SessionStore


@asynccontextmanager
async def lifespan(app: FastAPI):
    sched = None
    try:
        from app.news_digest.config import load_settings
        from app.news_digest.scheduler import start_scheduler, stop_scheduler

        try:
            settings = load_settings()
        except Exception:
            settings = None
        if settings is not None and settings.enabled:
            sched = start_scheduler(settings)
            app.state.news_digest_scheduler = sched
        yield
    finally:
        if sched is not None:
            from app.news_digest.scheduler import stop_scheduler

            stop_scheduler(sched)


def create_app(llm_client: LLMClient | None = None) -> FastAPI:
    settings = get_settings()
    skills_root = Path(__file__).resolve().parent / "skills"
    app = FastAPI(title="AI Skill Platform", lifespan=lifespan)
    app.state.settings = settings
    app.state.runtime = RuntimeService(
        registry=SkillRegistry.load_dir(skills_root),
        sessions=SessionStore(ttl_seconds=settings.session_ttl_seconds),
    )
    app.state.conversation = ConversationController(
        app.state.runtime,
        llm_client,
        chat_service=ChatService(app.state.runtime.sessions, settings),
        settings=settings,
    )
    register_exception_handlers(app)
    app.include_router(health_api.router)
    app.include_router(execute_api.router)
    app.include_router(chat_api.router)
    app.include_router(route_api.router)
    return app


app = create_app()
