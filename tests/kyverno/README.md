# Kyverno legacy-to-CEL P0 preparation

This directory contains **non-production** migration candidates and synthetic
fixtures. Nothing under `tests/kyverno/cel/` is referenced by the production
Argo CD application, policy Kustomization, chart values, or CI deployment path.
The CEL Kustomization exists only for local rendering. Static preparation is not
proof of engine equivalence and does not authorize production changes.

## Scope and comparison inputs

- `legacy/tests/` contains Kyverno CLI test inputs pointing at the Git-managed
  legacy policies; they are the old-engine oracle for those eight policies only.
- `cel/tests/` contains corresponding test inputs for the nine CEL validating
  candidates. `cel/policies/` contains seven Audit `ValidatingPolicy` objects,
  the coder-worker `ValidatingPolicy` and `MutatingPolicy`, and the
  `deny-kube-router-service-proxy` candidate.
- `e2e/fixtures/` contains synthetic Pod/controller resources and explicit
  AdmissionReview transition and mutation-order matrices. `update-transitions.json`
  intentionally labels unresolved outcomes `oracle-required`; the fixture tables
  are not engine observations and do not assert that CEL has passed. The
  MutatingPolicy candidate has no Kyverno `kyverno test` suite because the
  official CLI test documentation covers Kubernetes-native
  MutatingAdmissionPolicy, not Kyverno `MutatingPolicy`; the mutation-order
  matrix is an expected fixture table, not an observed engine result.
- The old `deny-kube-router-service-proxy` is known only as a live-only legacy
  policy, not a Git source file. Its synthetic comparison input is marked as a
  reconstruction and is **not** an authoritative legacy oracle.
- The legacy Audit policies use `allowExistingViolations: true`. No unverified
  CEL compatibility expression or broad UPDATE exemption is included. Until
  per-rule oldObject transitions have been measured with the pinned engines and
  a design owner decides compatibility, these Audit candidates are not
  adoptable. Existing-violation-to-new-violation and cross-rule transitions
  remain explicit release blockers.

Run the required local commands from the repository root:

```sh
python3 -m unittest discover -s tests -p 'test_kyverno_migration.py' -v
python3 -m unittest discover -s tests -v
kubectl kustomize tests/kyverno/cel
kubectl kustomize apps/security/kyverno-policies
kyverno-1.19.1 test tests/kyverno/legacy
kyverno-1.19.1 test tests/kyverno/cel
kyverno-1.20.0 test tests/kyverno/cel
```

The Kyverno commands are valid only when those exact verified binaries are
available. Do not substitute another version or infer a result from YAML
rendering. Record a missing binary or command error as **not run**, never PASS.

## Release blockers

1. Old 1.19.1 versus CEL 1.19.1 and 1.20.0 engine comparison, including missing,
   empty, zero-quantity, operation and oldObject transitions, optional anchors,
   controller autogen, regular versus init/ephemeral-container behavior, and all
   excluded namespaces.
2. Legacy `allowExistingViolations` and `skipBackgroundRequests` behavior for each
   rule, including background evaluation and every UPDATE transition; no broad
   UPDATE exception or new exception may be added to make tests pass.
3. Exact legacy source and engine behavior for the live-only
   `deny-kube-router-service-proxy` policy.
4. Authorized isolated admission environment and measured coexistence, failure,
   and rolling-upgrade behavior. Current failure paths include broad Audit
   validation scope and the coder-worker namespace condition; do not assume
   unrelated namespaces are always fail-open.
5. Administrator-approved safe UpdateRequest count, requestType and state
   aggregation; observed ReplicationController scope; and evidence that no
   pending work is lost through background pruning.

These blockers do not prevent completing static P0 preparation. They do prevent
production adoption or claiming equivalence.

## Staged runbook and human gates

A completed P0 card, local CLI result, or static Kustomize render is not
production approval. Every transition below requires a separate human-reviewed
Git change and a recorded observation. Do not use live `kubectl` edits, server
dry-run, hook bypass, direct Argo CD sync, or an old-chart rollback.

### S0 — P0 baseline and non-application

**Purpose:** preserve the current production baseline while preparing the
non-applied candidates and test inputs.

**Gate:** an independent exact-tree review confirms the candidates are only
under `tests/kyverno/cel/`, the production render is unchanged, and all CLI
results are distinguished from tests not run. Keep the existing legacy policies
and failed PreSync state intact; do not sync or change the cluster.

**Recovery:** make corrections only in this test-only worktree. If a candidate
would require a compatibility decision, leave it unresolved and return that
question to Sol; do not make it production-safe by broadening admission rules.

### S1 — P1a: temporarily remove child automation through Git

**Purpose:** prevent automated reconciliation from racing a later, explicitly
approved staging sequence. This is a Git-managed change to the affected child
Argo CD Application, not a live toggle.

**Gate:** the administrator approves the exact child Application and exact
automation fields to suspend. Preserve prune behavior unless a separate deletion
risk review explicitly approves otherwise. Confirm the Git change and remote
read-back before proceeding; identify a named operator responsible for restoring
automation.

**Recovery:** if staging is cancelled, restore the exact prior automation
settings through a reviewed Git change and verify the remote desired state. Do
not leave the child paused without an owner or silently change self-heal/prune.

### S2 — P1b: limited isolated CEL staging on 1.19.1

**Purpose:** exercise only the approved CEL candidates in an explicitly named,
authorized, isolated admission environment while legacy policies remain present.
This P0 tree itself is not a staging deployment package.

**Gate:** the administrator names and authorizes the isolation boundary, exact
candidate subset, rollback path, and owners. First pass all pinned old/CEL CLI
tests; close the oldObject, optional-anchor, quantity, namespace, controller,
mutation-order and live-only-policy blockers. Observe coexistence, admission
failure behavior, webhook readiness and a rolling change. No production or
cluster command is authorized by this runbook.

**Recovery:** on any mismatch or unavailable dependency, stop the stage, keep the
legacy policy set intact, and keep child automation suspended while the Git
state is reviewed. Revert only the staging-only Git changes through the
approved path; do not use a broad exception or bypass the PreSync hook.

### S3 — P2: separately approved legacy-policy removal

**Purpose:** remove legacy policies only after evidence establishes equivalent
coverage and the administrator separately approves exact resource identities.
Only policy resources are removed; Kyverno CRDs, including the legacy CRDs, are
retained.

**Gate:** capture the complete policy result matrix, including UpdateRequest
counts/requestType/state and ReplicationController observation, then obtain
independent exact-tree review and Sol adoption. The administrator must approve
legacy removal as its own Git change. Confirm no pending UpdateRequest work can
be lost before any prune-capable reconciliation.

**Recovery:** if removal is rejected or the evidence is incomplete, do not merge
or reconcile it. If already applied through an approved operation and a failure
occurs, keep automation suspended, preserve diagnostics, and use a separately
reviewed Git restoration only after confirming compatibility with the current
chart. Do not downgrade the chart or bypass hooks.

### S4 — P2: normal chart upgrade with PreSync intact

**Purpose:** perform the approved normal upgrade to the desired chart version
only after the policy-removal gate succeeds.

**Gate:** approve the chart upgrade independently, retain the PreSync hook, and
require its normal completion. Verify chart/engine version, admission readiness,
Argo health/sync, policy inventory, webhook behavior, controller coverage and
UpdateRequest observations. A failed PreSync is a stop condition, not a reason
to bypass the hook.

**Recovery:** if PreSync or readiness fails, stop further rollout and keep child
automation suspended. Record only redacted status and actionable diagnostic
facts. Do not force-sync, disable the hook, or roll back to the old chart.

### S5 — P3: verify, then restore child automation

**Purpose:** restore normal reconciliation only after the staged result is
stable and every release gate is closed.

**Gate:** the administrator confirms the independent review and Sol adoption,
all pinned test results, the exact intended production resource inventory,
healthy admission replicas, expected controller and namespace boundaries, no
unresolved UpdateRequests, and the successful normal PreSync/upgrade. Also
confirm, from read-only observation: the CRD migration completed successfully,
CRD `status.storedVersions` is `v1`, every CEL policy is Ready, the approved
allow/deny admission probes return the expected results, and the retained
report settings are unchanged. Restore the exact prior child automation
settings through Git and read them back. Kyverno CRDs are retained throughout
S3-S5: never delete or recreate them, and never down-migrate stored versions.

**Recovery:** if verification fails before restoration, leave automation
suspended and return to the relevant gate. If restoration itself does not
reconcile as expected, use the pre-approved Git recovery path and retain the
operator; do not improvise live changes. No step here is implied by this P0
implementation or its completion.
