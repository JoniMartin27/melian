# Tutorial: your first night sprint

> 🌐 **English** · [Español](../es/tutorial/first-cycle.md)

*This is a lesson — you'll build something real, step by step. ~20 minutes.*

By the end you will have run a complete governed work cycle: a contract, budget brakes, human signals, and a morning report — the whole point of the harness, experienced from the outside.

## 0. Prerequisites

```bash
git clone https://github.com/PDasilva22/melian.git
cd melian
python3 -m pytest tests/ -q   # 419 green = healthy checkout
```

## 1. Run the full-cycle demo (no API keys needed)

```bash
python3 examples/demo_e2e.py
```

Watch the output: a contract is drafted, fingerprinted, approved, executed with checkpoints, braked by budget, extended with a signature, validated and released. This is the anatomy of every cycle the harness runs.

## 2. Write your own contract

Create `my_first_contract.py`:

```python
from melian.core.smc import Contract, Effect, Postcondition, StateMachine, fingerprint

contract = Contract(
    contract_id="C-LEARN-1",
    purpose="learn the contract shape",
    scope_paths=("./",),
    allowed_effects=(Effect.READ, Effect.WRITE),
    allowed_commands=("echo",),
    forbidden_effects=(Effect.PUBLISH,),
    budget_effects=20,
    expires_at="2026-12-31T23:59:00Z",
    postconditions=(Postcondition(id="ok", description="always ok",
                                  check_command="echo ok"),),
)
print("fingerprint:", fingerprint(contract))
active = StateMachine().approve(contract)
print("state:", active.state)
```

Run it. Notice: **the six questions** (why/where/what/never/how much/until when) and that the fingerprint changes if you change *anything* — that's what a human approves: the exact bytes.

## 3. Leave a human signal

Signals are how you steer a running contract without blocking it:

```python
from melian.core.signals import SignalInbox

inbox = SignalInbox(".melian/inbox.jsonl")
inbox.leave(contract_id="C-LEARN-1",
            body={"direction": "focus on tests first"}, sender="you")
```

The executor drains the inbox at each checkpoint and applies signals — HOTL (human-on-the-loop), never a blocking prompt.

## 4. Run a governed action

```bash
melian-govern --contract C-LEARN-1 --action "run-tests" \
    --bus .melian/tutorial-bus.jsonl -- echo "governed!"
```

Now open `.melian/tutorial-bus.jsonl`: `action.started` and `action.completed` events are there — this is the audit trail every piece of work leaves in this system.

## 5. What's next

- [How-to: run a real night sprint](../how-to/run-a-night-sprint.md)
- [How-to: connect a real model](../how-to/connect-a-model.md)
- [Explanation: why contracts](../explanation/why-contracts.md)
