# How-to: use the governed CLI

> 🌐 **English** · [Español](../es/how-to/use-governed-cli.md)

Run any command as an audited contract action — the harness's own work runs through this.

```bash
melian-govern \
    --contract C-0001 \
    --action "run-tests" \
    --bus .melian/C-0001.jsonl \
    -- pytest tests/ -q
```

What happens:
1. `action.started` hits the bus (contract, agent, action name)
2. The command runs with **stdin closed** and a **process-tree kill** on timeout — no orphan processes, no stdin hangs
3. `action.completed` (or `.failed`) records the outcome and exit code

## With a policy engine

Pass a policy file and the gate decides before anything executes: deny fails closed, `require_approval` demands a signature, everything audited:

```bash
melian-govern --policy policies/my-policy.yaml --contract C-0001 \
    --action "git-commit" --bus .melian/C-0001.jsonl -- \
    sh -c "git add -A && git commit -m '…'"
```

## The stuck detector

Consecutive failures per contract trip `action.stuck` and abort (configurable); a sliding-window failure ratio catches flapping loops that never streak. Success only resets the streak if you pass a `success_validator`.
