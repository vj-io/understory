#!/usr/bin/env python
"""Answer the app's model calls through a signed-in Claude Code, for development on a machine without an API key.

    python scripts/claude_cli_gateway.py --port 8099
    ANTHROPIC_BASE_URL=http://127.0.0.1:8099 ANTHROPIC_API_KEY=local LLM_TIMEOUT_S=180 python -m understory.worker

It takes the one request shape `llm/client.py` sends (`POST /v1/messages` with the single tool `submit`), runs
`claude -p` once with that system prompt, those blocks and that schema, and returns the answer as a call to `submit`.
Validation, repair, budgets and the breaker stay in the app. The person's own settings, memory, hooks and tools are
switched off for each run. It listens on this machine only. Not for a deployment: use an API key there.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NOTE = "\n\nIn this session the `submit` tool is named `StructuredOutput`. Call it exactly once."


def command(body: dict) -> list[str]:
    system = "\n\n".join(b["text"] for b in body["system"])
    return ["claude", "-p", "--model", body["model"], "--effort", body["output_config"]["effort"],
            "--system-prompt", system + NOTE, "--json-schema", json.dumps(body["tools"][0]["input_schema"]),
            "--setting-sources", "", "--strict-mcp-config", "--tools", "", "--no-session-persistence",
            "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]


def ask(body: dict, timeout_s: float) -> tuple[int, dict]:
    env = {k: os.environ[k] for k in ("HOME", "PATH", "USER") if k in os.environ}
    line = json.dumps({"type": "user", "message": {"role": "user", "content": body["messages"][0]["content"]}})
    try:
        with tempfile.TemporaryDirectory() as empty:            # no project files or instructions within reach
            run = subprocess.run(command(body), input=line, capture_output=True, text=True, env=env, cwd=empty,
                                 timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return failure(504, "timeout_error", "claude did not answer in time")
    result = next((e for e in map(event, run.stdout.splitlines()) if e.get("type") == "result"), None)
    if result is None:
        return failure(502, "api_error", f"claude stopped with status {run.returncode} and no result")
    if result.get("is_error"):
        status = result.get("api_error_status") or 502
        return failure(429 if status == 429 else 502, "api_error", str(result.get("result"))[:200])
    answer, used = result.get("structured_output"), result["usage"]
    block = {"type": "text", "text": str(result.get("result"))} if answer is None else \
        {"type": "tool_use", "id": f"toolu_{uuid.uuid4().hex}", "name": "submit", "input": answer}
    models = [m for m in result.get("modelUsage", {}) if m.startswith(body["model"])]
    if not models:                                              # another model answered: never pass it off as this one
        return failure(502, "api_error", f"{body['model']} did not answer")
    return 200, {"id": f"msg_{uuid.uuid4().hex}", "type": "message", "role": "assistant", "model": models[0],
                 "content": [block], "stop_reason": "end_turn" if answer is None else "tool_use", "stop_sequence": None,
                 "usage": {k: used.get(k, 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                                       "cache_read_input_tokens")}}


def event(line: str) -> dict:
    try:
        found = json.loads(line)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def failure(status: int, kind: str, message: str) -> tuple[int, dict]:
    return status, {"type": "error", "error": {"type": kind, "message": message}}


class Handler(BaseHTTPRequestHandler):
    timeout_s = 170.0

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        status, reply = ask(body, self.timeout_s) if self.path == "/v1/messages" else \
            failure(404, "not_found_error", self.path)
        out = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *_):                                  # the app logs each call; bodies hold growers' data
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8099)
    ThreadingHTTPServer(("127.0.0.1", ap.parse_args().port), Handler).serve_forever()
