"""App factory. Settings, once created, are authoritative for the process."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import process as process_api
from app.cohere import ParseClient
from app.config import Settings, get_settings
from app.jobs import JobStore

logger = logging.getLogger("docparse")


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store.ensure()
        app.state.parse_client = ParseClient(app.state.settings)
        recovered = app.state.store.recover_interrupted()
        if recovered:
            logger.info("marked %d interrupted job(s) as failed", recovered)
        try:
            yield
        finally:
            await app.state.parse_client.aclose()

    app = FastAPI(title="docparse", version="0.1.0", lifespan=lifespan)
    app.state.settings = resolved
    app.state.store = JobStore(resolved.jobs_dir)
    app.state.parse_client = None
    app.state.tasks = set()
    app.include_router(process_api.router)
    return app


app = create_app()
