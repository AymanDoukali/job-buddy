import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db import get_session, make_engine
from app.main import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "extension_id", "")
    # Never let the suite pick up the real key from server/.env: tests must not call Eden AI.
    monkeypatch.setattr(settings, "edenai_api_key", "")
    app = create_app()
    with TestClient(app) as c:  # lifespan creates the token and migrates the tmp DB
        engine = make_engine(settings.db_url)
        Session = sessionmaker(bind=engine, expire_on_commit=False)

        def tmp_session():
            with Session() as s:
                yield s

        app.dependency_overrides[get_session] = tmp_session
        c.token = app.state.token
        c.bearer = {"Authorization": f"Bearer {c.token}"}
        yield c
        engine.dispose()
