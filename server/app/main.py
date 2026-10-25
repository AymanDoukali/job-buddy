from contextlib import asynccontextmanager

from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from alembic import command
from app.api import health, jobs, profile
from app.config import SERVER_DIR, settings
from app.security import load_or_create_token


def run_migrations() -> None:
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_DIR / "alembic"))
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    app.state.token = load_or_create_token()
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
    app.include_router(health.router)
    app.include_router(jobs.router)
    app.include_router(profile.router)
    return app


app = create_app()
