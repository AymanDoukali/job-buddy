import uvicorn

from app.config import settings
from app.security import load_or_create_token


def main() -> None:
    token = load_or_create_token()
    print(f"\nJob Buddy server on http://{settings.host}:{settings.port}")
    print(f"Pairing token (paste it in the extension side panel):\n\n  {token}\n")
    print(f"Token file: {settings.token_path}\n")
    uvicorn.run("app.main:app", host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
