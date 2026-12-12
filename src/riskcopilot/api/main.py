"""HTTP API entry point. Run with: uvicorn riskcopilot.api.main:app

HTTP API の入口。起動方法: uvicorn riskcopilot.api.main:app
"""

from fastapi import FastAPI

from riskcopilot import __version__
from riskcopilot.config import get_settings


def create_app() -> FastAPI:
    app = FastAPI(title="Payment Fraud and Dispute Operations Copilot", version=__version__)

    @app.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe. It touches no database, stream or LLM, so it answers even when they are down.

        生存確認。DB、ストリーム、LLM に触れないので、それらが止まっていても応答する。
        """
        return {"status": "ok", "version": __version__, "env": get_settings().app_env}

    return app


app = create_app()
