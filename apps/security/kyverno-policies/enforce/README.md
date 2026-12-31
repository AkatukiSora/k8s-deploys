# Enforce Policies

This directory holds policies that block non-compliant resources instead of only
reporting them. Each policy must be listed in `../kustomization.yaml` to take
effect, and must document its scope and rollback here.

## coder-worker-sandbox

- Scope: Pods and Pod templates in the `coder-worker` namespace. The webhook uses a
  `request.namespace` match condition, so `failurePolicy: Fail` does not affect
  other namespaces if Kyverno is unavailable.
- Mutates: `runtimeClassName: gvisor`, `automountServiceAccountToken: false`,
  and a default seccomp profile of `RuntimeDefault`.
- The mutation uses the PodSpec path for Pods, controllers and CronJobs. It
  preserves explicit seccomp profiles and other security context fields.
- Validation checks the runtime, disabled token automount, Pod and explicit
  regular/init container seccomp profiles, and CPU, memory and ephemeral-storage
  limits for regular containers. The Pod admission check also covers Pods
  created by controllers that Kyverno filters, such as ReplicaSets.
- Run `python3 tests/check_kyverno_admission.py CONTEXT` from the repository
  root. This sends synthetic server-side dry runs and checks both scopes.
- Roll back the mutation and validation together while retaining a verified
  enforcement path. See [the migration procedure](../../../../docs/kyverno-migration.md).
