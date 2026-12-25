"""Service entry point: the API of docs/openapi.yaml and the built client."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

import sqlalchemy.exc
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from starlette.exceptions import HTTPException

from ..config import settings
from . import problems, routes
from .security import Guard, too_large

CODES = {400: ("BAD_REQUEST", "The request could not be read"), 404: ("NOT_FOUND", "Nothing is here"),
         405: ("METHOD_NOT_ALLOWED", "That method is not allowed here")}


@asynccontextmanager
async def lifespan(_: FastAPI):
    pool = None
    if os.environ.get("EMBEDDED_WORKER", "").lower() in ("1", "true", "yes"):
        from ..worker import start_pool  # small deployments: the queue is worked in this process
        pool = start_pool()
    yield
    if pool:
        pool.join(25)


# The generated docs pages load scripts from a CDN, which the policy forbids: the contract is docs/openapi.yaml.
app = FastAPI(title="Understory", version="0.2.0", lifespan=lifespan, docs_url=None, redoc_url=None,
              openapi_url=None)
app.include_router(routes.router)
app.add_middleware(Guard)


def client_file(path: str) -> FileResponse | None:
    """A file of the built client, or its index for a route the client handles itself."""
    root = settings().static_dir.resolve()
    try:
        wanted = (root / path.lstrip("/")).resolve()
        found = wanted.is_relative_to(root) and wanted.is_file()
    except (ValueError, OSError):
        return None
    hashed = path.startswith("/assets/")
    if not found:
        wanted = root / "index.html"
        if hashed or not wanted.is_file():
            return None
    cache = "public, max-age=31536000, immutable" if hashed else "no-cache"
    return FileResponse(wanted, headers={"Cache-Control": cache})


@app.exception_handler(HTTPException)
def http_error(request: Request, exc: HTTPException):
    path = request.url.path
    if exc.status_code == 404 and request.method in ("GET", "HEAD") and path != "/api" \
            and not path.startswith("/api/") and (page := client_file(path)):
        return page
    if exc.status_code == 413:
        return too_large()
    code, title = CODES.get(exc.status_code, ("HTTP_ERROR", "The request failed"))
    return problems.response(exc.status_code, code, title, headers=exc.headers)


@app.exception_handler(problems.Problem)
def problem(_: Request, exc: problems.Problem):
    return problems.response(exc.status, exc.code, exc.title, exc.detail, exc.headers)


@app.exception_handler(RequestValidationError)
def invalid(_: Request, exc: RequestValidationError):
    # Where and why, never the value that was sent.
    detail = "; ".join(f"{'.'.join(map(str, e['loc'][1:])) or e['loc'][0]}: {e['msg']}" for e in exc.errors()[:8])
    return problems.response(422, "VALIDATION_ERROR", "The request is not valid", detail)


@app.exception_handler(sqlalchemy.exc.OperationalError)
def no_database(_: Request, __: sqlalchemy.exc.OperationalError):
    return problems.response(503, "DATABASE_UNAVAILABLE", "The database is not answering")
