from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = SERVER_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JOB_BUDDY_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8765
    data_dir: Path = REPO_DIR / "data"
    # Optional: pin the server to one extension ID. Empty = any chrome-extension:// origin
    # (the bearer token is still required).
    extension_id: str = ""

    @property
    def db_path(self) -> Path:
        return self.data_dir / "job_buddy.sqlite"

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"

    @property
    def token_path(self) -> Path:
        return self.data_dir / "token.txt"


settings = Settings()
