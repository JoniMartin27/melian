# How-to: add a model provider

> 🌐 **English** · [Español](../es/how-to/add-a-model-provider.md)

`IModelProvider` is the contract: `complete(ModelRequest) -> ModelResponse`, `capabilities()`, `support_status()`, token counting. The parametrized contract suite (`tests/adapters/test_contract.py`) validates any implementation.

For OpenAI-compatible endpoints you usually need **nothing new**: `OpenAICompatProvider` takes `base_url`, `api_key` and any `model` id — configuration, not code. For a different dialect: implement the interface with an injectable transport (see `openai_compat.py`), add the contract tests with a fake transport, and run a real canary before declaring SUPPORTED.
