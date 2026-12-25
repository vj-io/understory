"""Errors as application/problem+json with stable codes."""
from __future__ import annotations

from fastapi.responses import JSONResponse

MEDIA_TYPE = "application/problem+json"


class Problem(Exception):
    def __init__(self, status: int, code: str, title: str, detail: str | None = None,
                 headers: dict[str, str] | None = None):
        super().__init__(code)
        self.status, self.code, self.title, self.detail, self.headers = status, code, title, detail, headers


def response(status: int, code: str, title: str, detail: str | None = None,
             headers: dict[str, str] | None = None) -> JSONResponse:
    body = {"code": code, "title": title} | ({"detail": detail} if detail else {})
    return JSONResponse(body, status_code=status, media_type=MEDIA_TYPE, headers=headers)
