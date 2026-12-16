from contextlib import asynccontextmanager

from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from alembic import command
from app.ai import build_client
from app.api import (
    ai,
    applications,
    apply,
    cv,
    health,
    jobs,
    letter,
    master,
    matches,
    profile,
    tailor,
)
from app.config import (
    SERVER_DIR,
    load_apply_config,
    load_cv_config,
    load_match_config,
    load_tailor_config,
    settings,
)
from app.errors import register_error_handlers
from app.security import load_or_create_token


def run_migrations() -> None:
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_DIR / "alembic"))
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    app.state.token = load_or_create_token()
    app.state.ai, app.state.ai_config, app.state.ai_reason = build_client()
    app.state.cv_config = load_cv_config()
    app.state.match_config = load_match_config()  # a bad value stops the server, loudly
    app.state.apply_config = load_apply_config()
    app.state.tailor_config = load_tailor_config()
    run_migrations()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Job Buddy", version="0.1.0", lifespan=lifespan)

    origin = (
        rf"^chrome-extension://{settings.extension_id}$"
        if settings.extension_id
        else r"^chrome-extension://[a-p]{32}$"
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=origin,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(jobs.router)
    app.include_router(applications.router)
    app.include_router(matches.router)
    app.include_router(cv.router)
    app.include_router(tailor.router)
    app.include_router(letter.router)
    app.include_router(master.router)
    app.include_router(apply.router)
    app.include_router(profile.router)
    app.include_router(ai.router)
    return app


app = create_app()
