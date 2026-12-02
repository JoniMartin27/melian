# How-to: connect a real model

> 🌐 **English** · [Español](../es/how-to/connect-a-model.md)

Connect any OpenAI-compatible endpoint; the model becomes configuration, not code.

## Steps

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

## With governance (budget + accounting)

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

Notes:
- Unknown models are auto-registered in the PriceBook with a **marked approximate** default price and a `pricing.unknown` event — edit `prices.json` for exact numbers.
- Every call emits `llm.call` (model, provider, real tokens) — that's unconditional.
