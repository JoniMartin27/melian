"""anthropic-shim — Claude Code on top of any OpenAI-compatible API.

.. note::
   Component of **Melian** (100% original, stdlib).

Problem
-------
Claude Code speaks ONLY the Anthropic Messages dialect
(``POST /v1/messages``). Many gateways (including the harness's
model registry one) expose only the OpenAI dialect
(``/v1/chat/completions``). Without translation, Claude Code
cannot use those models.

Solution
--------
A local proxy that:

1. listens on ``http://127.0.0.1:<port>`` speaking Anthropic;
2. translates request, response, and **SSE streaming** to OpenAI;
3. forwards to the real endpoint with the key as Bearer.

Usage
-----
>>> from melian.adapters.agents.anthropic_shim import AnthropicShim
>>> shim = AnthropicShim(target="https://api.your-endpoint.example/v1",
...                      api_key="...").start()
>>> # Claude Code:
>>> #   ANTHROPIC_BASE_URL=http://127.0.0.1:<port>
>>> #   ANTHROPIC_AUTH_TOKEN=<any non-empty value>
>>> #   ANTHROPIC_MODEL=glm5.3-flash
>>> shim.stop()

The translation functions are PURE (tested without network); the
server is a thin shell on top.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional


# ---------------------------------------------------------------------------
# Pure translation: Anthropic -> OpenAI
# ---------------------------------------------------------------------------

def _content_to_text(content) -> str:
    """Anthropic content (str or blocks) -> plain OpenAI text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        partes = [b.get("text", "") for b in content
                  if isinstance(b, dict) and b.get("type") == "text"]
        return "\n".join(p for p in partes if p)
    return ""


def _blocks_to_openai_content(blocks: list) -> tuple:
    """Anthropic blocks of a message -> (text, tool_calls).

    - text -> plain text
    - tool_use -> OpenAI tool_calls (arguments serialized)
    """
    textos, tool_calls = [], []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            textos.append(b.get("text", ""))
        elif b.get("type") == "tool_use":
            tool_calls.append({
                "id": b.get("id", "call_shim"),
                "type": "function",
                "function": {
                    "name": b.get("name", ""),
                    "arguments": json.dumps(b.get("input", {})),
                },
            })
    return "\n".join(t for t in textos if t), tool_calls


def anthropic_to_openai(body: dict) -> dict:
    """Anthropic Messages request -> OpenAI chat/completions request.

    Also translates the tool loop: ``tools`` (schemas),
    ``tool_choice``, and the ``tool_result`` blocks coming back
    (the result the client executes maps to OpenAI role=tool
    messages).
    """
    messages = []
    system = body.get("system")
    if system:
        messages.append({"role": "system",
                         "content": _content_to_text(system)})
    for m in body.get("messages", []):
        role = m.get("role", "user")
        content = m.get("content")
        if (role == "user" and isinstance(content, list) and
                any(isinstance(b, dict) and b.get("type") == "tool_result"
                    for b in content)):
            # tool results: one role=tool message per
            # tool_result (OpenAI requires them separated)
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    resultado = b.get("content", "")
                    if isinstance(resultado, list):
                        resultado = _content_to_text(resultado)
                    messages.append({"role": "tool",
                                     "tool_call_id": b.get("tool_use_id",
                                                           "call_shim"),
                                     "content": str(resultado)})
                    # text blocks glued to the tool_result: as text
            extra = _content_to_text([b for b in content
                                      if isinstance(b, dict)
                                      and b.get("type") == "text"])
            if extra:
                messages.append({"role": "user", "content": extra})
            continue
        if isinstance(content, list):
            texto, tool_calls = _blocks_to_openai_content(content)
            if tool_calls:
                msg = {"role": role, "content": texto or None}
                msg["tool_calls"] = tool_calls
                messages.append(msg)
                continue
            content = texto
        messages.append({"role": role, "content":
                         content if isinstance(content, str) else
                         _content_to_text(content)})
    out: dict = {
        "model": body.get("model", ""),
        "messages": messages,
    }
    # tools: Anthropic schemas -> OpenAI functions
    if body.get("tools"):
        out["tools"] = [
            {"type": "function",
             "function": {"name": t.get("name", ""),
                          "description": t.get("description", ""),
                          "parameters": t.get("input_schema",
                                              {"type": "object"})}}
            for t in body["tools"] if isinstance(t, dict)]
    if body.get("tool_choice"):
        tc = body["tool_choice"]
        tipo = tc.get("type")
        if tipo == "any":
            out["tool_choice"] = "required"
        elif tipo == "auto":
            out["tool_choice"] = "auto"
        elif tipo == "tool":
            out["tool_choice"] = {"type": "function",
                                  "function": {"name": tc.get("name", "")}}
    if body.get("max_tokens") is not None:
        out["max_tokens"] = body["max_tokens"]
    if body.get("temperature") is not None:
        out["temperature"] = body["temperature"]
    if body.get("stream"):
        out["stream"] = True
        # the shim translates chunk by chunk: usage information
        out["stream_options"] = {"include_usage": True}
    return out


# ---------------------------------------------------------------------------
# Pure translation: OpenAI -> Anthropic
# ---------------------------------------------------------------------------

def _tool_calls_to_blocks(tool_calls: list) -> list:
    """OpenAI tool_calls -> Anthropic tool_use blocks."""
    bloques = []
    for tc in tool_calls or []:
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function", {}) or {}
        try:
            entrada = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            entrada = {"_raw": fn.get("arguments", "")}
        bloques.append({"type": "tool_use",
                        "id": tc.get("id", "call_shim"),
                        "name": fn.get("name", ""),
                        "input": entrada})
    return bloques


def openai_to_anthropic(data: dict) -> dict:
    """OpenAI response -> Anthropic Messages response.

    An OpenAI tool_calls is translated to ``tool_use`` blocks
    (what Claude Code executes); stop_reason ``tool_calls`` ->
    ``tool_use``.
    """
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message", {}) or {}
    text = message.get("content") or ""
    content = []
    if text:
        content.append({"type": "text", "text": text})
    content.extend(_tool_calls_to_blocks(message.get("tool_calls")))
    stop = {"stop": "end_turn", "length": "max_tokens",
            "tool_calls": "tool_use"}.get(
        choice.get("finish_reason", "stop"), "end_turn")
    usage = data.get("usage", {}) or {}
    return {
        "id": data.get("id", "msg_shim"),
        "type": "message",
        "role": "assistant",
        "content": content,
        "model": data.get("model", ""),
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens", 0)),
            "output_tokens": int(usage.get("completion_tokens", 0)),
        },
    }


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _sse_chunks(sse_text: str):
    """Iterates the JSON data: lines of an OpenAI SSE."""
    for line in sse_text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            continue


def _assemble_chunks(sse_text: str) -> dict:
    """Assembles the chunks of an OpenAI SSE into the final message.

    Concatenated text + tool_calls assembled by index (the
    arguments arrive in fragments) + stop_reason + usage.
    """
    texto_partes: list = []
    tool_calls: dict = {}   # index -> {id, name, arguments}
    stop_reason = None
    uso: dict = {}
    for chunk in _sse_chunks(sse_text):
        uso = chunk.get("usage") or uso
        choice = (chunk.get("choices") or [{}])[0]
        delta = choice.get("delta", {}) or {}
        if delta.get("content"):
            texto_partes.append(delta["content"])
        for tc in delta.get("tool_calls") or []:
            idx = tc.get("index", 0)
            slot = tool_calls.setdefault(
                idx, {"id": None, "name": "", "arguments": ""})
            if tc.get("id"):
                slot["id"] = tc["id"]
            fn = tc.get("function", {}) or {}
            if fn.get("name"):
                slot["name"] += fn["name"]
            if fn.get("arguments"):
                slot["arguments"] += fn["arguments"]
        if choice.get("finish_reason"):
            stop_reason = choice["finish_reason"]
    return {"text": "".join(texto_partes),
            "tool_calls": [tool_calls[i] for i in sorted(tool_calls)],
            "stop_reason": stop_reason or "stop",
            "usage": uso}


def openai_sse_to_anthropic_sse(sse_text: str, model: str,
                                message_id: str) -> str:
    """OpenAI SSE (chat.completion_chunk) -> Anthropic SSE.

    Anthropic protocol that Claude Code consumes:
    message_start -> [content_block_* per block] -> message_delta
    -> message_stop. The blocks: text and EACH tool_use (with its
    arguments assembled from the streaming fragments).
    """
    msg = _assemble_chunks(sse_text)
    out = [_sse_event("message_start", {
        "type": "message_start",
        "message": {"id": message_id, "type": "message",
                    "role": "assistant", "model": model,
                    "content": [], "stop_reason": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0}}})]
    bloques = []
    if msg["text"]:
        bloques.append({"tipo": "text", "texto": msg["text"]})
    for tc in msg["tool_calls"]:
        try:
            entrada = json.loads(tc["arguments"] or "{}")
        except json.JSONDecodeError:
            entrada = {"_raw": tc["arguments"]}
        bloques.append({"tipo": "tool_use", "id": tc["id"],
                        "nombre": tc["name"], "input": entrada})
    for i, b in enumerate(bloques):
        if b["tipo"] == "text":
            out.append(_sse_event("content_block_start", {
                "type": "content_block_start", "index": i,
                "content_block": {"type": "text", "text": ""}}))
            out.append(_sse_event("content_block_delta", {
                "type": "content_block_delta", "index": i,
                "delta": {"type": "text_delta", "text": b["texto"]}}))
            out.append(_sse_event("content_block_stop", {
                "type": "content_block_stop", "index": i}))
        else:
            out.append(_sse_event("content_block_start", {
                "type": "content_block_start", "index": i,
                "content_block": {"type": "tool_use", "id": b["id"],
                                  "name": b["nombre"],
                                  "input": {}}}))
            out.append(_sse_event("content_block_delta", {
                "type": "content_block_delta", "index": i,
                "delta": {"type": "input_json_delta",
                          "partial_json": json.dumps(b["input"])}}))
            out.append(_sse_event("content_block_stop", {
                "type": "content_block_stop", "index": i}))
    stop = {"stop": "end_turn", "length": "max_tokens",
            "tool_calls": "tool_use"}.get(msg["stop_reason"], "end_turn")
    out.append(_sse_event("message_delta", {
        "type": "message_delta",
        "delta": {"stop_reason": stop, "stop_sequence": None},
        "usage": {"output_tokens":
                  int((msg.get("usage") or {}).get("completion_tokens", 0))}}))
    out.append(_sse_event("message_stop", {"type": "message_stop"}))
    return "".join(out)


# ---------------------------------------------------------------------------
# Server: a thin shell over the translations
# ---------------------------------------------------------------------------

class AnthropicShim:
    """Local Anthropic->OpenAI proxy (see the module docstring).

    Parameters
    ----------
    target
       Base URL of the OpenAI-compatible endpoint (e.g.
       ``https://api.your-endpoint.example/v1``).
    api_key
       Key — travels ONLY to the real endpoint, as Bearer.
    host, port
       Local listening address (port=0: a free port is chosen).
    """

    def __init__(self, target: str, api_key: str,
                 host: str = "127.0.0.1", port: int = 0,
                 log_path: Optional[str] = None):
        self._target = target.rstrip("/")
        self._api_key = api_key
        self._host = host
        self._port = port
        self._log_path = log_path
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def _log(self, linea: str) -> None:
        """Request trace (optional) — for debugging canaries."""
        if not self._log_path:
            return
        with open(self._log_path, "a", encoding="utf-8") as f:
            f.write(linea + "\n")

    @property
    def url(self) -> str:
        """The base_url that Claude Code should use (ANTHROPIC_BASE_URL)."""
        if self._server is None:
            raise RuntimeError("shim not started")
        return f"http://{self._host}:{self._server.server_address[1]}"

    def start(self) -> "AnthropicShim":
        shim = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, code: int, body: dict,
                       sse: Optional[str] = None):
                if sse is not None:
                    raw = sse.encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type",
                                     "text/event-stream")
                else:
                    raw = json.dumps(body).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type",
                                     "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):  # noqa: N802
                largo = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(largo) or b"{}")
                # careful: Claude Code requests /v1/messages?beta=true —
                # the PATH is compared without the query string (finding
                # from the real canary,)
                ruta = self.path.split("?")[0]
                shim._log(f"POST {self.path} "
                          f"stream={body.get('stream')} "
                          f"model={body.get('model')}")
                if ruta.endswith("/count_tokens"):
                    # cheap estimate: ~4 chars/token
                    texto = json.dumps(body.get("messages", ""))
                    self._reply(200, {"input_tokens":
                                      max(1, len(texto) // 4)})
                    return
                if not ruta.endswith("/messages"):
                    self._reply(404, {"error": {"type":
                                    "not_found_error",
                                    "message": self.path}})
                    return
                shim._handle_messages(body, self._reply)

            def do_GET(self):  # noqa: N802
                self._reply(404, {"error": {"type": "not_found_error",
                                            "message": self.path}})

            def log_message(self, *args):
                pass   # silent: the harness is the one that logs

        self._server = ThreadingHTTPServer((self._host, self._port),
                                            Handler)
        self._thread = threading.Thread(target=self._server.serve_forever,
                                         daemon=True)
        self._thread.start()
        return self

    def _handle_messages(self, body: dict, reply) -> None:
        """Translates, calls the real endpoint, and replies."""
        import urllib.request
        import urllib.error
        openai_body = anthropic_to_openai(body)
        pide_stream = bool(body.get("stream"))
        req = urllib.request.Request(
            f"{self._target}/chat/completions",
            data=json.dumps(openai_body).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self._api_key}"},
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                if pide_stream:
                    # translate the SSE on the fly, line by line
                    self._stream_translate(resp, body, reply)
                else:
                    data = json.loads(resp.read().decode("utf-8"))
                    reply(200, openai_to_anthropic(data))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            reply(e.code, {"type": "error", "error": {
                "type": "api_error", "message": detail}})
        except Exception as e:  # noqa: BLE001
            reply(502, {"type": "error", "error": {
                "type": "api_error", "message": str(e)[:300]}})

    def _stream_translate(self, resp, body: dict, reply) -> None:
        """Reads the OpenAI SSE and replies with the full Anthropic SSE."""
        chunks = []
        for line in resp:
            texto = line.decode("utf-8", "replace").strip()
            if texto.startswith("data:"):
                chunks.append(texto)
        sse = openai_sse_to_anthropic_sse(
            "\n".join(chunks), model=body.get("model", ""),
            message_id="msg_shim")
        reply(200, {}, sse=sse)

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
