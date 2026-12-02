> 🌐 [English](../../how-to/add-a-model-provider.md) · **Español** — la versión inglesa es la autoritativa

# How-to: añadir un proveedor de modelos

`IModelProvider` es el contrato: `complete(ModelRequest) -> ModelResponse`, `capabilities()`, `support_status()`, conteo de tokens. La suite parametrizada de contratos (`tests/adapters/test_contract.py`) valida cualquier implementación.

Para endpoints OpenAI-compatibles normalmente **no necesitas nada nuevo**: `OpenAICompatProvider` acepta `base_url`, `api_key` y cualquier id de `model` — configuración, no código. Para un dialecto distinto: implementa la interfaz con un transporte inyectable (ver `openai_compat.py`), añade los tests de contrato con un transporte falso, y ejecuta un canary real antes de declarar SUPPORTED.
