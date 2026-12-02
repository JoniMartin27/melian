> 🌐 [English](../../how-to/connect-a-model.md) · **Español** — la versión inglesa es la autoritativa

# How-to: conectar un modelo real

Conecta cualquier endpoint OpenAI-compatible; el modelo pasa a ser configuración, no código.

## Pasos

```python
import os
from melian.adapters.providers.openai_compat import OpenAICompatProvider
from melian.adapters.base import ModelRequest

provider = OpenAICompatProvider(
    base_url="https://your-endpoint/v1",
    api_key=os.environ["YOUR_API_KEY"],
    model="the-model-id",
)
response = provider.complete(ModelRequest(prompt="Say OK"))
print(response.text, response.usage.input_tokens, response.usage.output_tokens)
```

## Con gobernanza (presupuesto + contabilidad)

```python
from melian.adapters.pipeline import ProviderPipeline
from melian.adapters.middleware.sentinel import BudgetLedger, BudgetSentinel
from melian.adapters.middleware.cost_recorder import CostRecorder
from melian.core.bus import EventBus
from melian.core.costs import CostLedger, PriceBook

bus = EventBus()
pricebook = PriceBook(path="prices.json", bus=bus)
pricebook.set("the-model-id", input_per_m=0.5, output_per_m=1.5)
costs = CostLedger(bus=bus, pricebook=pricebook)

pipeline = ProviderPipeline(
    provider,
    BudgetSentinel(BudgetLedger(budget=40.0)),   # the brake
    CostRecorder(costs, model="the-model-id",
                 provider="your-endpoint"),
)
response = pipeline.complete(ModelRequest(
    prompt="Say OK", metadata={"contract_id": "C-1"}))
print(costs.summary("C-1").render())   # tokens + model + cost
```

Notas:
- Los modelos desconocidos se registran automáticamente en el PriceBook con un precio por defecto **marcado como aproximado** y un evento `pricing.unknown` — edita `prices.json` para tener los números exactos.
- Cada llamada emite `llm.call` (modelo, proveedor, tokens reales) — eso es incondicional.
