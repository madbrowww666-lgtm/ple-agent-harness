# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Local pre-flight verifier for the deliverables an agent claims.

OUR CUSTOMIZATION, after the Kaggle benchmark starter template's nop /
oracle agent pattern (see the workspace notes in REPO_RUJUKAN_HERMES.md):
before an expensive evaluator run is trusted, a cheap local gate checks
that what the agent says it delivered is actually there and well-formed.
`serve.py` runs the verifier when the agent declares the task done; a
failed verdict is fed back to the model for a single retry
(`MAX_RETRIES`), and every verdict is written to the task log either way.

Two modes, chosen by `VERIFIER_MODE` (see `from_env`):

- `nop`: the control. Accepts everything, runs no checks; a run gated by
  the nop verifier behaves exactly like the stock harness, so nop vs
  oracle runs isolate the gate's effect.
- `oracle`: checks the agent's produced artifacts against the task's
  expected outputs, as far as the kit exposes them. The serve protocol's
  task message carries no task id and no deliverable list, and the real
  graders never enter the task container, so expectations come from
  three sources, in this order:
  1. expectation fields on the task message itself (`deliverables`,
     `expected_outputs`, `outputs`), when an evaluator sends them;
  2. the public dev set's declared file deliverables
     (`DEV_DELIVERABLES`, from `ple/eval/dev_set.yaml` at the revision
     pinned there). A dev deliverable becomes an expectation only when
     its task directory exists in the container, which is what marks
     the running task as that dev task;
  3. the absolute paths the agent's final message claims as
     deliverables (the system prompt requires the summary to name them).

  Per expected path the probe (a small Python script written into the
  container's /tmp and run through the session's exec) checks existence,
  non-emptiness (files: size > 0; directories: at least one file inside)
  and a format sanity check by extension: zip-family files must be
  readable zips with entries (docx/xlsx must carry
  `[Content_Types].xml`), `.py` must compile, `.json` must parse, `.ifc`
  must carry the ISO-10303-21 header, plain-text extensions must decode
  as UTF-8. The oracle is a pre-flight gate, not the benchmark grader:
  it proves the deliverables exist and are well-formed, never that
  their content scores. When nothing checkable is exposed (a world-app
  task whose products live behind MCP, say), the verdict is
  `unverified`, which passes: the gate never blocks on no evidence.

  One more check rides on a run-start baseline: `serve.py` calls
  `OracleVerifier.snapshot()` when the run begins, recording each
  declared expectation's (exists, size, files, mtime). A task image may
  SHIP its deliverable path (the dc_model tasks ship a starter
  `output/solution.py`), and existence checks alone cannot tell that
  starter from a produced file — run 47946457430 scored 0.0 on a task
  whose untouched starter passed this gate. So `verify()` also fails a
  baselined path that is byte- and mtime-identical to its run-start
  state: unchanged since the run started means the agent did not
  produce it. With no snapshot (or a failed one), the check is skipped
  and the gate behaves exactly as before.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import shlex
from typing import Any

import taskbridge

# How many times a failed verdict may send the agent back to work.
MAX_RETRIES = 1

# The dev set's declared FILE deliverables, copied from
# `ple/eval/dev_set.yaml` (tasks_revision
# b3857a3fea39a695e18f845d4a88f29442e96e75). Each row is (deliverable
# path, its task directory): the directory's presence in the container
# activates the expectation. The dev set's directory deliverables
# (`/app/files/`, `/filesystem/`, ...) are not listed: they name whole
# trees every task shares, so they cannot identify a task or a missing
# product. Rubric-graded tasks declare only directory deliverables, so
# for them the oracle relies on the claimed-paths source.
DEV_DELIVERABLES: tuple[tuple[str, str], ...] = (
    ("/app/files/dc_model__hall_seed000_d000__mep_routing/output/solution.py",
     "/app/files/dc_model__hall_seed000_d000__mep_routing"),
    ("/app/files/dc_model__hall_seed005_d100__mep_routing/output/solution.py",
     "/app/files/dc_model__hall_seed005_d100__mep_routing"),
    ("/filesystem/dc_structural__eor_revision__blind/output/submission.zip",
     "/filesystem/dc_structural__eor_revision__blind"),
    ("/filesystem/filesystem/dc_structural__eor_revision__blind/output/submission.zip",
     "/filesystem/filesystem/dc_structural__eor_revision__blind"),
    ("/filesystem/dc_structural__foundation_strategy__blind/output/submission.zip",
     "/filesystem/dc_structural__foundation_strategy__blind"),
    ("/filesystem/filesystem/dc_structural__foundation_strategy__blind/output/submission.zip",
     "/filesystem/filesystem/dc_structural__foundation_strategy__blind"),
    ("/app/files/frontier__DCBim__p6_002/submission/model.ifc",
     "/app/files/frontier__DCBim__p6_002"),
    ("/filesystem/field_eng__constructability_4d__blind/output/submission.zip",
     "/filesystem/field_eng__constructability_4d__blind"),
    ("/filesystem/filesystem/field_eng__constructability_4d__blind/output/submission.zip",
     "/filesystem/filesystem/field_eng__constructability_4d__blind"),
    ("/filesystem/final_batch4__electrical_task12_conveyance_study__blind/output/submission.zip",
     "/filesystem/final_batch4__electrical_task12_conveyance_study__blind"),
    ("/filesystem/final_batch4__electrical_task17_ec_0205_d100__blind/output/submission.zip",
     "/filesystem/final_batch4__electrical_task17_ec_0205_d100__blind"),
    ("/filesystem/final_batch4__electrical_task8_electrical_specs__blind/output/submission.zip",
     "/filesystem/final_batch4__electrical_task8_electrical_specs__blind"),
    ("/filesystem/final_batch4__mechanical_task3_ct_heat_lcc__blind/output/submission.zip",
     "/filesystem/final_batch4__mechanical_task3_ct_heat_lcc__blind"),
    ("/filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind/output/submission.zip",
     "/filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind"),
    ("/filesystem/final_batch4__structural_task5_wind_diaphragm_shear__blind/output/submission.zip",
     "/filesystem/final_batch4__structural_task5_wind_diaphragm_shear__blind"),
    ("/filesystem/final_batch4__structural_task6_seismic_diaphragm_shear__blind/output/submission.zip",
     "/filesystem/final_batch4__structural_task6_seismic_diaphragm_shear__blind"),
    ("/filesystem/final_batch4__structural_task7_roof_deck_design__blind/output/submission.zip",
     "/filesystem/final_batch4__structural_task7_roof_deck_design__blind"),
    ("/filesystem/electrical__lv_cable_sizing__blind/output/submission.zip",
     "/filesystem/electrical__lv_cable_sizing__blind"),
    ("/filesystem/filesystem/electrical__lv_cable_sizing__blind/output/submission.zip",
     "/filesystem/filesystem/electrical__lv_cable_sizing__blind"),
)

# Where the probe script is written inside the task container. /tmp is
# scratch in every task image and never a deliverable path.
PROBE_PATH = "/tmp/harness_verifier_probe.py"

# The probe: one JSON spec list in argv[1], one JSON report on stdout.
# Each spec is {"path": ..., "task_dir": ... or null}; a spec is
# inactive (skipped, reported with "active": false) when its task_dir
# is set but absent. Format checks keyed by extension live here, inside
# the container, so large deliverables are never pulled into the
# harness: only the small JSON report crosses back.
PROBE_SOURCE = '''\
import json
import os
import sys
import zipfile

OFFICE = (".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp")
TEXT = (".txt", ".md", ".csv", ".tsv", ".log")


def format_check(path, ext):
    """Returns (ok or None, detail) for the format sanity check."""
    try:
        if ext == ".zip" or ext in OFFICE:
            if not zipfile.is_zipfile(path):
                return False, "not a readable zip archive"
            with zipfile.ZipFile(path) as zf:
                names = zf.namelist()
            if not names:
                return False, "zip archive has no entries"
            if ext in OFFICE and "[Content_Types].xml" not in names:
                return False, "office file without [Content_Types].xml"
            return True, f"zip with {len(names)} entries"
        if ext == ".py":
            import py_compile

            py_compile.compile(path, cfile="/tmp/_verifier_probe.pyc",
                               doraise=True)
            return True, "compiles"
        if ext == ".json":
            with open(path, encoding="utf-8") as fh:
                json.load(fh)
            return True, "parses as JSON"
        if ext == ".ifc":
            with open(path, "rb") as fh:
                head = fh.read(256)
            if b"ISO-10303-21" not in head:
                return False, "no ISO-10303-21 header (not an IFC file)"
            return True, "IFC header present"
        if ext in TEXT:
            with open(path, "rb") as fh:
                fh.read(8192).decode("utf-8")
            return True, "UTF-8 text"
    except Exception as exc:  # the check itself failed: report, not crash
        return False, f"{type(exc).__name__}: {exc}"
    return None, ""


def probe(spec):
    path, task_dir = spec["path"], spec.get("task_dir")
    out = {"path": path, "active": True, "exists": False, "is_dir": False,
           "size": 0, "files": 0, "mtime": 0.0, "format_ok": None,
           "format_detail": ""}
    if task_dir and not os.path.isdir(task_dir):
        out["active"] = False
        return out
    if os.path.isdir(path):
        out.update(exists=True, is_dir=True,
                   mtime=os.path.getmtime(path))
        for root, _, names in os.walk(path):
            out["files"] += len(names)
            for name in names:
                try:
                    stamp = os.path.getmtime(os.path.join(root, name))
                except OSError:
                    continue
                out["mtime"] = max(out["mtime"], stamp)
            if out["files"] > 100000:
                break
        return out
    if not os.path.isfile(path):
        return out
    out.update(exists=True, size=os.path.getsize(path),
               mtime=os.path.getmtime(path))
    ok, detail = format_check(path, os.path.splitext(path)[1].lower())
    out.update(format_ok=ok, format_detail=detail)
    return out


specs = json.loads(sys.argv[1])
print(json.dumps({"results": [probe(spec) for spec in specs]}))
'''

# Absolute paths in the agent's final message: files (last segment has
# an extension) and directories (trailing slash). The lookbehind keeps
# URL tails ("https://host/a/b") from matching as paths.
_FILE_PATH_RE = re.compile(
    r"(?<![\w.:/-])/(?:[\w.@+~-]+/)*[\w.@+~-]*\.[\w]+"
)
_DIR_PATH_RE = re.compile(r"(?<![\w.:/-])/(?:[\w.@+~-]+/)+(?![\w.@+~-])")
_MAX_CLAIMED = 16  # claimed paths checked per verdict, first ones win
_MAX_EXPECTATIONS = 40  # probe specs per verify() call


class Check:
  """One checked expectation: what was looked at and what was found."""

  def __init__(self, name: str, path: str, ok: bool, detail: str):
    self.name = name
    self.path = path
    self.ok = ok
    self.detail = detail

  def to_dict(self) -> dict[str, Any]:
    """Returns this check as a JSON-serializable dictionary."""
    return {
        "name": self.name,
        "path": self.path,
        "ok": self.ok,
        "detail": self.detail,
    }


class Verdict:
  """The structured outcome of one `verify()` call.

  `status` is `"pass"` (every check ran green), `"fail"` (at least one
  check ran red; `passed` is False and the retry loop may fire), or
  `"unverified"` (nothing checkable was exposed; passes, but the log
  line says so, so an unverified run is never mistaken for a checked
  one).
  """

  def __init__(
      self,
      mode: str,
      status: str,
      checks: list[Check] | None = None,
      reason: str = "",
  ):
    self.mode = mode
    self.status = status
    self.checks = checks or []
    self.reason = reason

  @property
  def passed(self) -> bool:
    """Whether the run may end (anything but an explicit failure)."""
    return self.status != "fail"

  def to_dict(self) -> dict[str, Any]:
    """Returns this verdict as a JSON-serializable dictionary."""
    return {
        "mode": self.mode,
        "status": self.status,
        "passed": self.passed,
        "reason": self.reason,
        "checks": [c.to_dict() for c in self.checks],
    }

  def summary(self) -> str:
    """Returns a one-line evidence string for the task log."""
    failed = [c for c in self.checks if not c.ok]
    line = (
        f"verifier[{self.mode}]: {self.status.upper()}"
        f" ({len(self.checks) - len(failed)}/{len(self.checks)} checks"
        f" ok) — {self.reason}"
    )
    for c in failed[:4]:
      line += f"; FAILED {c.name} {c.path}: {c.detail}"
    return line

  def feedback(self) -> str:
    """Returns the message sent back to the model after a failure."""
    if self.status == "unverified":
      return (
          "A local verifier could not confirm any deliverable before"
          " this run ends: no file you produced could be checked. If"
          " the task is complete, answer again with your summary and"
          " name the path of each file you delivered, exactly as it"
          " exists in the container. If the deliverables are not"
          " produced yet, keep working and produce them now — do not"
          " answer again until they exist."
      )
    lines = [
        "A local verifier checked the deliverables before this run"
        " ends, and some are not in place yet:",
    ]
    for c in self.checks:
      if not c.ok:
        lines.append(f"- {c.path}: {c.detail}")
    lines.append(
        "Fix exactly these, then answer again with your summary of the"
        " deliverables (the path of each file). Do not redo work that"
        " is already in place."
    )
    return "\n".join(lines)


class NopVerifier:
  """The control verifier: accepts everything, checks nothing."""

  mode = "nop"

  async def verify(
      self, session: taskbridge.Session, final_message: str
  ) -> Verdict:
    """Returns a passing verdict without touching the container."""
    del session, final_message  # the control runs no checks at all
    return Verdict(
        self.mode, "pass", reason="nop control: no checks run"
    )


class OracleVerifier:
  """Checks claimed and declared deliverables inside the container."""

  mode = "oracle"

  def __init__(
      self,
      dev_deliverables: tuple[tuple[str, str], ...] = DEV_DELIVERABLES,
  ):
    self.dev_deliverables = dev_deliverables
    # Run-start probe rows by path, recorded by `snapshot()`; `None`
    # until one is taken. The unchanged-since-start check in `verify()`
    # compares against these rows and is skipped for paths without one.
    self.baseline: dict[str, dict[str, Any]] | None = None

  async def _probe(
      self, session: taskbridge.Session, specs: list[dict[str, Any]]
  ) -> dict[str, dict[str, Any]]:
    """Runs the probe over `specs` in the container.

    Args:
      session: The task session, used for `write_file` and `exec`.
      specs: Expectation specs as built by `expectations()`.

    Returns:
      The probe report rows keyed by path.

    Raises:
      taskbridge.TaskError: When the session refuses the probe.
      KeyError: When the probe output carries no report.
      ValueError: When the probe output is not JSON.
    """
    await session.write_file(PROBE_PATH, PROBE_SOURCE)
    result = await session.exec(
        "python3 "
        + shlex.quote(PROBE_PATH)
        + " "
        + shlex.quote(
            json.dumps([
                {"path": s["path"], "task_dir": s["task_dir"]}
                for s in specs
            ])
        ),
        120,
    )
    report = json.loads(result["output"][result["output"].index("{"):])
    return {r["path"]: r for r in report["results"]}

  async def snapshot(self, session: taskbridge.Session) -> None:
    """Records the declared expectations' state at the run's start.

    Called by `serve.py` when the run begins. Only the task-message
    and dev-set expectations are probed (no final message exists yet).
    A failed snapshot leaves `baseline` as `None`, and `verify()` then
    skips the unchanged check: the gate never blocks on its own
    failure.

    Args:
      session: The task session, used for `write_file` and `exec`.
    """
    try:
      probed = await self._probe(session, self.expectations(session, ""))
    except (taskbridge.TaskError, KeyError, ValueError):
      return
    self.baseline = {
        path: row for path, row in probed.items() if row["active"]
    }

  def expectations(
      self, session: taskbridge.Session, final_message: str
  ) -> list[dict[str, Any]]:
    """Builds the expectation list from the three documented sources.

    Args:
      session: The task session (its `task` dict and `workdir`).
      final_message: The agent's closing summary text.

    Returns:
      Spec dictionaries `{"path", "source", "task_dir"}` in source
      order (task message, dev set, claimed), deduplicated by path and
      capped at `_MAX_EXPECTATIONS`. Dev-set specs carry their
      `task_dir`; the probe activates them only when it exists.
    """
    specs: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(path: Any, source: str, task_dir: str | None = None) -> None:
      if not isinstance(path, str) or not path.startswith("/"):
        return
      path = path.rstrip("/") or "/"
      if path in seen or path == PROBE_PATH or len(path) > 300:
        return
      seen.add(path)
      specs.append({"path": path, "source": source, "task_dir": task_dir})

    task = session.task if isinstance(session.task, dict) else {}
    for field in ("deliverables", "expected_outputs", "outputs"):
      declared = task.get(field)
      if isinstance(declared, list):
        for path in declared:
          add(path, f"task:{field}")
    for path, task_dir in self.dev_deliverables:
      add(path, "dev-set", task_dir)
    claimed = _FILE_PATH_RE.findall(final_message or "") + (
        _DIR_PATH_RE.findall(final_message or "")
    )
    for path in claimed[:_MAX_CLAIMED]:
      add(path, "claimed")
    return specs[:_MAX_EXPECTATIONS]

  async def verify(
      self, session: taskbridge.Session, final_message: str
  ) -> Verdict:
    """Probes the expectations in the container and builds the verdict.

    Args:
      session: The task session, used for `write_file` and `exec`.
      final_message: The agent's closing summary text.

    Returns:
      A `Verdict`: `fail` when an active expectation is missing, empty
      or malformed; `pass` when every active expectation checks out;
      `unverified` when no expectation was active or the probe itself
      could not run (the gate never blocks on its own failure).
    """
    specs = self.expectations(session, final_message)
    try:
      probed = await self._probe(session, specs)
    except (taskbridge.TaskError, KeyError, ValueError) as exc:
      return Verdict(
          self.mode,
          "unverified",
          reason=f"the verifier probe could not run ({exc})",
      )
    sources = {s["path"]: s["source"] for s in specs}
    checks: list[Check] = []
    for path, source in sources.items():
      row = probed.get(path)
      if row is None or not row["active"]:
        continue  # a dev deliverable of some other task: not ours
      label = f"exists[{source}]"
      if not row["exists"]:
        checks.append(Check(label, path, False, "missing"))
        continue
      if row["is_dir"]:
        ok = row["files"] > 0
        checks.append(Check(
            label,
            path,
            ok,
            f"directory holding {row['files']} file(s)"
            if ok
            else "directory is empty",
        ))
      else:
        checks.append(Check(
            label,
            path,
            row["size"] > 0,
            f"{row['size']} bytes" if row["size"] > 0 else "empty file",
        ))
        if row["format_ok"] is not None:
          checks.append(Check(
              f"format[{source}]",
              path,
              bool(row["format_ok"]),
              row["format_detail"],
          ))
      base = (self.baseline or {}).get(path)
      if base and base["exists"]:
        # The path already held content when the run started (a task
        # image may ship its deliverable as a starter): only a changed
        # state proves the agent produced it. Files compare on size +
        # mtime, directories on file count + newest mtime.
        if row["is_dir"]:
          unchanged = (
              row["files"] == base["files"]
              and row["mtime"] == base["mtime"]
          )
        else:
          unchanged = (
              row["size"] == base["size"]
              and row["mtime"] == base["mtime"]
          )
        checks.append(Check(
            f"changed[{source}]",
            path,
            not unchanged,
            "unchanged since the run started — still the file the"
            " task shipped with, not a produced deliverable"
            if unchanged
            else "changed since the run started",
        ))
    failed = [c for c in checks if not c.ok]
    if failed:
      return Verdict(
          self.mode,
          "fail",
          checks,
          reason=(
              f"{len(failed)} of {len(checks)} deliverable checks"
              " failed"
          ),
      )
    if checks:
      return Verdict(
          self.mode,
          "pass",
          checks,
          reason=f"all {len(checks)} deliverable checks ok",
      )
    return Verdict(
        self.mode,
        "unverified",
        reason=(
            "no checkable deliverable was exposed: the task message"
            " declares none, no dev-set task directory is present, and"
            " the final message names no file path"
        ),
    )


def from_env() -> NopVerifier | OracleVerifier | None:
  """Builds the verifier `VERIFIER_MODE` selects.

  Returns:
    An `OracleVerifier` for `oracle` (the default) or an unset value,
    a `NopVerifier` for `nop`, and `None` for `off` (the gate is
    skipped entirely). Any other value also yields the oracle: a typo
    must not silently disable the gate.
  """
  mode = (os.environ.get("VERIFIER_MODE") or "oracle").strip().lower()
  if mode == "off":
    return None
  if mode == "nop":
    return NopVerifier()
  return OracleVerifier()
