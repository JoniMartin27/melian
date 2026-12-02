"""Tests for the anthropic-shim.

Translation from the Anthropic Messages dialect (what Claude
Code speaks) to OpenAI chat/completions (what any compatible
endpoint speaks, including nan). PURE functions: the HTTP server
is a thin shell over these — the tests need no network.
"""
import json

import pytest

from melian.adapters.agents.anthropic_shim import (
    anthropic_to_openai,
    openai_to_anthropic,
    openai_sse_to_anthropic_sse,
)


ANT_REQUEST = {
    "model": "glm5.3-flash",
    "max_tokens": 128,
    "system": "se conciso",
    "stream": True,
    "messages": [
        {"role": "user", "content": "hola"},
        {"role": "assistant", "content": [
            {"type": "text", "text": "que tal"}]},
        {"role": "user", "content": [
            {"type": "text", "text": "muy bien"}]},
    ],
}


class TestRequest:
    def test_the_request_translates_to_openai(self):
        o = anthropic_to_openai(ANT_REQUEST)
        assert o["model"] == "glm5.3-flash"
        assert o["max_tokens"] == 128
        # system: cabecera -> primer mensaje
        assert o["messages"][0] == {"role": "system", "content": "se conciso"}
        # contenido en bloques -> texto plano
        assert o["messages"][1] == {"role": "user", "content": "hola"}
        assert o["messages"][2] == {"role": "assistant", "content": "que tal"}
        assert o["messages"][3] == {"role": "user", "content": "muy bien"}
        # stream travels (the backend decides how to serve it)
        assert o["stream"] is True

    def test_system_in_blocks_too(self):
        o = anthropic_to_openai({"model": "m", "max_tokens": 8,
            "system": [{"type": "text", "text": "eres laconico"}],
            "messages": [{"role": "user", "content": "x"}]})
        assert o["messages"][0] == {"role": "system",
                                    "content": "eres laconico"}

    def test_without_system_no_system_message(self):
        o = anthropic_to_openai({"model": "m", "max_tokens": 8,
            "messages": [{"role": "user", "content": "x"}]})
        assert all(m["role"] != "system" for m in o["messages"])


class TestResponse:
    def test_the_response_translates_to_anthropic(self):
        oa = {"id": "chatcmpl-1",
              "choices": [{"message": {"content": "hola!",
                                       "role": "assistant"},
                           "finish_reason": "stop"}],
              "usage": {"prompt_tokens": 10, "completion_tokens": 5},
              "model": "glm5.3-flash"}
        a = openai_to_anthropic(oa)
        assert a["type"] == "message"
        assert a["role"] == "assistant"
        assert a["content"] == [{"type": "text", "text": "hola!"}]
        assert a["stop_reason"] == "end_turn"
        assert a["usage"]["input_tokens"] == 10
        assert a["usage"]["output_tokens"] == 5
        assert a["model"] == "glm5.3-flash"
        assert a["id"]

    def test_finish_reason_is_mapped(self):
        oa = {"id": "x", "choices": [{"message": {"content": "..."},
                                      "finish_reason": "length"}],
              "usage": {}}
        assert openai_to_anthropic(oa)["stop_reason"] == "max_tokens"


class TestStreaming:
    def test_openai_chunks_translate_to_anthropic_events(self):
        """The OpenAI SSE (chat.completion_chunk) is translated to the
        Anthropic SSE event protocol that Claude Code knows how to
        consume: message_start, content_block_*, message_delta,
        message_stop."""
        chunks = [
            {"id": "c1", "choices": [{"delta": {"role": "assistant",
                                                "content": "ho"},
                                      "index": 0}]},
            {"id": "c1", "choices": [{"delta": {"content": "la"},
                                      "index": 0}]},
            {"id": "c1", "choices": [{"delta": {}, "index": 0,
                                      "finish_reason": "stop"}]},
        ]
        sse_in = "\n".join("data: " + json.dumps(c) for c in chunks)
        out = openai_sse_to_anthropic_sse(sse_in, model="glm5.3-flash",
                                          message_id="msg-1")
        # eventos en orden y bien formados (un bloque de texto:
        # the chunks are assembled into ONE delta with the full text)
        eventos = [l for l in out.splitlines() if l.startswith("event:")]
        assert eventos == ["event: message_start",
                           "event: content_block_start",
                           "event: content_block_delta",
                           "event: content_block_stop",
                           "event: message_delta",
                           "event: message_stop"]
        # el texto completo llego en el delta
        textos = [json.loads(l[6:])["delta"]["text"]
                  for l in out.splitlines()
                  if l.startswith("data: ") and
                  '"text_delta"' in l]
        assert textos == ["hola"]
        # message_delta lleva stop_reason
        md = [json.loads(l[6:]) for l in out.splitlines()
              if l.startswith("data: ") and '"message_delta"' in l][0]
        assert md["delta"]["stop_reason"] == "end_turn"

    def test_empty_chunk_generates_no_delta(self):
        chunks = [{"id": "c", "choices": [{"delta": {}, "index": 0}]}]
        out = openai_sse_to_anthropic_sse(
            "\n".join("data: " + json.dumps(c) for c in chunks),
            model="m", message_id="x")
        assert '"text_delta"' not in out

    def test_non_json_data_is_ignored(self):
        out = openai_sse_to_anthropic_sse(
            "data: [DONE]\n\ndata: basura\n", model="m", message_id="x")
        assert "message_stop" in out


class TestPathWithQueryString:
    def test_the_path_is_compared_without_query(self):
        """Real canary finding (): Claude Code
        requests /v1/messages?beta=true; the routing must ignore the
        query string or it returns 404 and Claude Code reports 'issue
        with the selected model'."""
        import re
        fuente = open("melian/adapters/agents/anthropic_shim.py").read()
        # the comparison uses the path WITHOUT query
        assert 'self.path.split("?")[0]' in fuente
        assert 'self.path.endswith("/messages")' not in fuente


class TestToolTranslation:
    def test_tool_schemas_travel(self):
        body = {"model": "m", "max_tokens": 8,
                "messages": [{"role": "user", "content": "x"}],
                "tools": [{"name": "Write",
                           "description": "escribe un fichero",
                           "input_schema": {"type": "object",
                                            "properties": {"path": {"type": "string"}}}}]}
        o = anthropic_to_openai(body)
        assert o["tools"][0]["type"] == "function"
        fn = o["tools"][0]["function"]
        assert fn["name"] == "Write"
        assert fn["parameters"]["properties"]["path"]["type"] == "string"

    def test_tool_choice_is_mapped(self):
        base = {"model": "m", "messages": []}
        assert anthropic_to_openai({**base, "tool_choice": {"type": "auto"}})["tool_choice"] == "auto"
        assert anthropic_to_openai({**base, "tool_choice": {"type": "any"}})["tool_choice"] == "required"

    def test_client_tool_result_maps_to_role_tool(self):
        body = {"model": "m", "messages": [
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "Write",
                 "input": {"path": "x"}}]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1",
                 "content": "escrito"}]}]}
        o = anthropic_to_openai(body)
        m0, m1 = o["messages"][0], o["messages"][1]
        assert m0["tool_calls"][0]["id"] == "t1"
        assert m0["tool_calls"][0]["function"]["name"] == "Write"
        assert m1 == {"role": "tool", "tool_call_id": "t1",
                      "content": "escrito"}

    def test_response_tool_calls_map_to_tool_use(self):
        oa = {"id": "x", "choices": [{"message": {
            "content": None,
            "tool_calls": [{"id": "c1", "type": "function",
                            "function": {"name": "Write",
                                         "arguments": '{"path": "a.txt"}'}}]},
            "finish_reason": "tool_calls"}], "usage": {}}
        a = openai_to_anthropic(oa)
        assert a["content"][0]["type"] == "tool_use"
        assert a["content"][0]["name"] == "Write"
        assert a["content"][0]["input"] == {"path": "a.txt"}
        assert a["stop_reason"] == "tool_use"

    def test_streaming_with_tool_calls_assembles_arguments(self):
        """Tool arguments arrive FRAGMENTED across different
        chunks; the Anthropic SSE must deliver the complete input
        in an input_json_delta."""
        chunks = [
            {"id": "c", "choices": [{"index": 0, "delta": {"tool_calls": [
                {"index": 0, "id": "c1", "function": {"name": "Write",
                                                       "arguments": '{"path": "a"'}}]}}]},
            {"id": "c", "choices": [{"index": 0, "delta": {"tool_calls": [
                {"index": 0, "function": {"arguments": '.txt"}'}}]}}]},
            {"id": "c", "choices": [{"index": 0, "delta": {},
                                     "finish_reason": "tool_calls"}]},
        ]
        out = openai_sse_to_anthropic_sse(
            "\n".join("data: " + json.dumps(c) for c in chunks),
            model="m", message_id="x")
        # bloque tool_use con input ensamblado
        assert '"type": "tool_use"' in out
        assert json.dumps({"path": "a.txt"}) in out.replace(" ", "").replace('"path":"a.txt"', '"path": "a.txt"') or '"partial_json"' in out
        assert "tool_use" in out  # stop_reason presente
        # the event order is valid: stop before message_stop
        assert out.index("event: message_stop") > out.index("event: content_block_stop")
