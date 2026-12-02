"""OpenAICompatProvider — generic OpenAI-compatible adapter.

.. note::
   Component of **Melian**. It speaks the OpenAI
   chat/completions dialect with Bearer: it works for ANY
   endpoint and model that implements it. The model is
   configuration, not code — switching models (or compatible
   providers) doesn't touch a single line (real R8).

Decisions:
- Stdlib only (urllib): the harness carries no dependencies.
- Injectable HTTP transport: tests and CI without network or
  keys; the real canary injects the real one.
- The key is NEVER persisted nor travels in the payload: only
  in the transport header.
- Configurable error class (`error_cls`): concrete adapters
  (e.g. HermesProvider) raise THEIR error, which inherits
  from OpenAICompatError — both catch levels work.

Typical use
-----------
>>> p = OpenAICompatProvider(base_url="https://api.your-endpoint.example/v1",
...                          api_key=os.environ["KEY"], model="qwen4-max")
>>> resp = p.complete(ModelRequest(prompt="summarize the state"))
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Callable, Optional

from ..base import (
    Capabilities,
    FinishReason,
    IModelProvider,
    ModelRequest,
    ModelResponse,
    SupportStatus,
    Usage,
)


class OpenAICompatError(Exception):
    """OpenAI-compatible adapter error, actionable."""


#: signature of the injectable transport: (url, payload, api_key) -> dict
Transport = Callable[[str, dict, str], dict]


def _urllib_post_json(url: str, payload: dict, api_key: str) -> dict:
    """Real transport: JSON POST with Bearer via urllib (stdlib)."""
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise OpenAICompatError(
            f"the API responded {e.code}: {detail}"
        ) from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise OpenAICompatError(f"network failure against {url}: {e}") from e


class OpenAICompatProvider(IModelProvider):
    """Generic adapter for OpenAI-compatible APIs.

    Parameters
    ----------
    base_url
       Endpoint root, e.g. ``https://<host>/v1``.
    api_key
       Credential (header only, never payload).
    model
       Model identifier — configuration, not code.
    transport
       Injectable transport (tests/CI without network).
    name
       Adapter name in the registry (default
       ``openai-compat``).
    error_cls
       Error class to raise (concrete adapters set their
       own, always a subclass of OpenAICompatError).
    """

    name = "openai-compat"

    def __init__(self, base_url: str, api_key: str, model: str = "glm5.3",
                 transport: Optional[Transport] = None,
                 name: Optional[str] = None,
                 error_cls: type = OpenAICompatError):
        if not base_url or not api_key:
            raise error_cls("base_url and api_key are required")
        self.name = name or type(self).name
        self._error_cls = error_cls
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._api_key = api_key
        self._model = model
        self._transport = transport or _urllib_post_json

    # -- IModelProvider ---------------------------------------------------
    def complete(self, request: ModelRequest) -> ModelResponse:
        messages = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        for role, content in request.history:
            messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": request.prompt})

        payload: dict = {"model": self._model, "messages": messages}
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.temperature is not None:
            payload["temperature"] = request.temperature

        try:
            data = self._transport(self._url, payload, self._api_key)
        except OpenAICompatError as e:
            # keep the concrete adapter's class (e.g.
            # HermesProviderError) without losing the message
            if isinstance(e, self._error_cls):
                raise
            raise self._error_cls(str(e)) from e
        except Exception as e:
            raise self._error_cls(f"transport failure: {e}") from e

        try:
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
            finish = choice.get("finish_reason", "stop")
        except (KeyError, IndexError, TypeError) as e:
            raise self._error_cls(
                f"malformed API response (missing choices/message): "
                f"{str(data)[:200]}"
            ) from e

        usage_raw = data.get("usage", {}) or {}
        usage = Usage(
            input_tokens=int(usage_raw.get("prompt_tokens", 0)),
            output_tokens=int(usage_raw.get("completion_tokens", 0)),
            cost=0.0,  # the real cost is applied by the Sentinel with prices
        )
        finish_reason = {
            "stop": FinishReason.STOP,
            "length": FinishReason.LENGTH,
        }.get(finish, FinishReason.ERROR)

        return ModelResponse(
            text=text,
            finish_reason=finish_reason,
            usage=usage,
            raw=data,
        )

    def capabilities(self) -> Capabilities:
        return Capabilities(
            streaming=False,       # falls back to complete in chunks (base)
            tool_calling=False,    # will be enabled with the tools dialect
            context_window=128_000,
        )

    def support_status(self) -> SupportStatus:
        return SupportStatus(
            status="SUPPORTED",
            evidence=(
                "generic OpenAI-compatible adapter; contract suite in "
                "tests/adapters/test_openai_compat.py with a fake transport; "
                "real canary against the API in scripts/canary_hermes.py"
            ),
        )
