# Image pins

The image that a Helm chart or an upstream manifest ships is the default.
Do not override it unless there is a concrete reason, and state that reason in
the file.

## Rule

An image override needs an inline `# why:` comment directly above the pin.
Overrides are:

- Helm values `image.*` (including `tag`, `repository`, `digest`)
- Kustomize image patches
- CNPG `imageName` and similar fields that replace an operator default

An override without a `why` comment is treated as unnecessary and is removed.
Update or delete the comment when its reason no longer applies.

Valid reasons are concrete: an incompatibility (for example a CPU level or a
flag the newer image rejects), a security fix that the chart does not yet
ship, or an upstream manifest that references the wrong image. "Renovate keeps
it current" is not a reason.

Image fields that a raw manifest must set (Deployment, Job, CephCluster) are
not overrides and need no comment.

Dropping an override may upgrade the workload to the chart default. That is
acceptable. A downgrade, or any risk to stateful data (databases), is not:
keep the pin and document why.

## Auditing an override

1. Download the pinned chart (`curl` the `.tgz` URL listed in the repository's
   `index.yaml`; Helm is not required). Read its `values.yaml` and the
   `appVersion` in `Chart.yaml`. Identical values and keys the chart no longer
   reads are safe to delete. A different version is a real upgrade or
   downgrade.
2. For a Kustomize image patch, fetch the upstream manifest at the pinned
   `?ref=` and read its actual `image:`. An upstream tag can reference an older
   image than its own version, which makes the patch necessary.
3. Check `git log` for the file and the `packageRules` in `renovate.json` for a
   hold reason before calling a pin reasonless.
4. Put the `why` comment above the `image:` key, not between `image:` and
   `tag:`, where a Renovate regex matches across the two lines.
