"""Run the local Escence API with uvicorn."""

import os

import uvicorn


def main() -> None:
    host = os.environ.get("ESCENCE_API_HOST", "127.0.0.1")
    port = int(os.environ.get("ESCENCE_API_PORT", "8000"))
    uvicorn.run("escence.api.app:app", host=host, port=port)


if __name__ == "__main__":
    main()
