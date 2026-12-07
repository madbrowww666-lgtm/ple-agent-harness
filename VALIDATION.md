# VALIDATION — GitHub Actions eval route (prepared 2026-12-04)

What was checked while preparing this tree, what passed, and — plainly —
what could **not** be checked here and still has to happen before the first
real eval run.

## Passed (this preparation session)

1. **Workflow YAML syntax** — `.github/workflows/eval.yml` parses cleanly
   (PyYAML `safe_load`); jobs present: `setup`, `validate`, `eval`,
   `combine`. (Local PyYAML 1.1 reads the `on:` key as boolean `True`;
   that is a quirk of the local parser — GitHub's parser treats `on:` as
   the trigger key, the standard spelling.)
2. **Embedded Python syntax** — all 3 Python blocks embedded in the
   workflow (task-list extractor, `model_api` swap, results summarizer)
   compile cleanly.
3. **Results parser matches the kit** — the summarizer's `results.json`
   schema was verified field-by-field against `write_results()` in
   `ple/eval/run.py` (top-level `tasks` list of dicts with
   `id`/`score`/`measured`/`status`, top-level `unmeasured` list).
4. **Every workflow command traced to a kit source** (no invented
   commands):

   | Workflow step | Source |
   |---|---|
   | `uv tool install harbor==0.20.0 --with websockets` | `ple/eval/README.md`, "Before you run" |
   | `uv run python eval/run.py <entry> --env-file local.env --tasks <id> --out <dir> --trials 1` | `ple/eval/README.md`, "Run the dev set" (flags `--tasks`, `--out`, `--trials` documented there) |
   | `uv run python -m kit validate <entry>` | run and recorded OK in workspace `VERIFIER_LOG.md` (2026-12-03) |
   | `uv run python -m kit artifacts <entry> --from <run dir>` | `ple/docs/artifacts.md`, recovery path |
   | `uv run python -m kit artifacts <entry>` / `uv run python -m kit check <entry>` | `ple/docs/artifacts.md`, "Check before you submit" |
   | Env names `HF_TOKEN`, `MODEL_API_KEY`, `OPENAI_API_KEY`, `JUDGE_BASE_URL`, `JUDGE_API_KEY`, `JUDGE_MODEL`, `--env-file` | `ple/eval/README.md`, "Before you run" |
   | `model_base_url` field in `submission.yaml` | `ple/eval/README.md`, "A model you serve yourself" |
5. **No secrets in this tree** — the files authored during preparation
   contain no token or key values; the workflow reads every credential
   from GitHub Actions secrets at run time and writes them only into
   `ple/local.env` on the ephemeral runner (covered by ple's `.gitignore`,
   never uploaded).

## NOT validated — read this before the first run

- **Harness sources are not copied into this tree yet.** `serve.py`,
  `taskbridge.py`, `verifier.py`, `requirements.txt`, `submission.yaml`
  and `LICENSE` still have to be copied from the workspace
  (`my-harness2/` + `ple/LICENSE`) — see step 0 of
  `RUNBOOK_GITHUB_ACTIONS.md`. This preparation session's first workspace
  listing was flagged by an execution-risk check, so the existing code
  files were deliberately not copied or executed here.
- **`py_compile` of the harness modules was not re-run.** Last recorded
  result: OK on 2026-12-03 (`VERIFIER_LOG.md`). The workflow's `validate`
  job (`kit validate`) is the first live re-check of the copied tree and
  gates the eval matrix.
- **The verifier behavioral suite was not re-run.** Last recorded result:
  **14/14 assertion groups PASS** on 2026-12-03 (`VERIFIER_LOG.md`). The
  suite file itself (`/tmp/test_verifier.py`) no longer exists — /tmp did
  not persist — so the suite must be recreated from the description in
  `VERIFIER_LOG.md` before it can be re-run. The 14/14 figure is a
  historical record, not a fresh result.
- **Nothing about the eval itself is proven yet.** No Docker run of any
  dev task has ever completed for this entry (local VM cannot run
  Docker; that is the reason this Actions route exists).

## Platform risks recorded for the first run (from kit docs + GitHub docs)

- **Job ceiling vs task budget:** a hosted job stops at 6 hours; a dev
  task's agent budget is 360 minutes, plus image build (≥1 h allowed) and
  grading. A worst-case task cannot finish inside one job. Mitigation in
  the workflow: one task per job, `results.json` is checkpointed every
  30 s and uploaded with `if: always()`. A task killed at the ceiling is
  unmeasured and must be re-run or accepted as 0.
- **Runner size:** public-repo standard Linux runner = 4 vCPU / 16 GB
  RAM; the kit sizes a full-set slot at 6 CPUs / 16.25 GB. Single-task
  jobs still run, but the box is oversubscribed (task container + serve +
  egress), and the kit warns timed verifiers score lower under CPU
  contention.
- **Disk:** ~14 GB free on the runner image before cleanup; the kit
  wants ~10 GB for base images and the 12 rubric tasks' world images
  total ~17 GB. The workflow frees disk first and each job builds only
  its own task's image, but the largest single world image has never
  been measured — a disk-full failure on a rubric task is possible.
- **Artifact storage:** Free-plan artifact storage is 500 MB; uploads
  are deliberately limited to `results.json`, `export.json`, the
  exported `artifacts/` and logs, with 14-day retention.
- **Free tier facts (GitHub docs, checked 2026-12-04):** standard
  GitHub-hosted runners are free with unlimited minutes on **public**
  repositories; 20 concurrent jobs on the Free plan (the 29-task matrix
  runs in two waves); larger runners are **not** free, so the workflow
  uses only `ubuntu-latest` standard runners.

## Parent completion — 2026-12-04 10:19 WIB
Step 0 copy done by the parent agent: serve.py, taskbridge.py, verifier.py, requirements.txt, submission.yaml copied from my-harness2/; LICENSE (Apache 2.0, matching submission.yaml's declaration) copied from ple/. Secret-scan grep over the copied files: no hits. py_compile on serve.py + taskbridge.py + verifier.py: OK. Remaining: runbook steps 1+ (GitHub repo creation + push via web UI + secrets) — parent browser work.
