# PLE Agent Harness — Team Nyoba YouTube

Our entry for the Kaggle hackathon **Agent Harness on Physical-Engineering's
Last Exam (PLE)** (Google). The harness is a WebSocket serve-protocol agent
(`serve.py` + `taskbridge.py`) based on the official `custom-openai` sample,
with two customizations:

1. **Budget clamp** (`taskbridge.TokenBudget` + `PRICING_TABLE`): per-task
   cumulative token budget with staged nudges at 25/50/75% of the context
   budget, a persistent nudge at ≥90%, forced compaction on context overflow,
   and a graceful finish when the task budget (`TASK_TOKEN_BUDGET`) is used
   up. Pattern: CLM harness budget accounting × gemma-swe-agent TokenBudget.
2. **Local verifier gate** (`verifier.py`): when the agent declares a task
   done, an in-container oracle probe checks that its claimed deliverables
   exist and are well-formed (office-zip structure, JSON parse, IFC header,
   UTF-8 text, …). One failed verdict earns exactly one retry with feedback;
   `nop` mode is the no-op control, `off` disables the gate
   (`VERIFIER_MODE` env).

Declared model: `google-cloud/gpt-oss-120b` (see `submission.yaml`).

## Layout (competition format)

| Path | What |
|---|---|
| `submission.yaml` | Model declaration, install and serve commands, env |
| `serve.py` | Agent loop (protocol entry point) |
| `taskbridge.py` | Serve-protocol bridge + budget clamp |
| `verifier.py` | Local verifier gate (nop / oracle) |
| `requirements.txt` | Pinned `openai`, `websockets` |
| `LICENSE` | Apache-2.0 |
| `artifacts/` | Dev-set outputs — **added by the eval run, not present yet** |
| `.github/workflows/eval.yml` | Free GitHub Actions route that produces `artifacts/` |

## Dev-set eval (29 public tasks)

The eval runs in GitHub Actions (Docker is unavailable on our local VM):
Actions → *PLE dev-set eval* → Run workflow. The 29 tasks run as a matrix of
single-task jobs on our own model (allowed by the rules; the committed
`model_api` stays a `google-cloud/<id>`), and a combine job merges the
exported `artifacts/` with `kit artifacts` and re-checks the assembled entry
with `kit check`. Full procedure, secrets, and known risks:
`RUNBOOK_GITHUB_ACTIONS.md` in the team's harness workspace.

Locally (with Docker), the same eval is:

```bash
# from a google-research/ple checkout, entry in a sibling folder
uv run python -m kit validate ../<this-repo>
uv run python eval/run.py ../<this-repo> --env-file local.env
uv run python -m kit check ../<this-repo>
```

## Status

- Harness customization steps 1 (budget clamp) and 2 (verifier gate): done,
  behaviorally tested 14/14 (see workspace logs).
- `artifacts/`: **not yet generated** — first full Actions eval pending.
- Competition deadline: 5 Jan 2027, 23:59 UTC. One submission per team.
