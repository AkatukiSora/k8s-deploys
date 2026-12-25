# Hermes Agent bootstrap

This is an intentionally internal-only, manually synchronized bootstrap for
Hermes Agent. The child Argo CD Application has no automated sync policy:
creation of `installs/hermes.yaml` creates the Application, but an operator
must review and synchronize its resources before the workload starts.

## Security boundary

- The main `hermes` container uses the official Hermes Agent `0.21.7` image,
  pinned to `sha256:444b42594e7f467425872fc35e077a227d377f0fe0726bc818706d62175fad8b`.
  The init containers and other existing sidecars remain pinned to the prior
  `v2026.9.7` image digest `sha256:63bfb6d732f49a55d453e801057273785cc61e0f6ee43db3fa2f2a79846301b7`;
  `vikunja-read-proxy` remains pinned to the `0.21.7` digest above. Do not
  replace any of these pins with a floating tag.
- The only public exposure is the Webapp (see [Webapp](#webapp)); there is no
  other API exposure, host mount, or privileged mode. The Discord gateway accepts only the users stored in the
  1Password-managed `hermes-discord` Secret.
- Kubernetes API observation is deliberately separate from GitHub access. The
  ServiceAccount remains `automountServiceAccountToken: false`; only the Hermes
  container receives an explicit short-lived projected token. The projected
  volume's `defaultMode: 0444` makes that token readable by the non-root Hermes
  process without exposing it to
  other containers. Its custom ClusterRole is read-only and permits cluster-wide
  observation of workload metadata and ConfigMaps. Pod logs are granted through
  an explicit `pods/log` rule with only `get`; logs and ConfigMaps can contain
  sensitive operational data and must not be copied into issues or chat without
  redaction. Read-only rules also cover the CRDs of the platform components
  deployed from this repository (Argo CD, CloudNativePG and Barman Cloud, Rook
  Ceph, Kyverno and its policy reports, MetalLB, Prometheus Operator rules and
  monitors, VolSync), CRD definitions, and the Trivy Operator's namespaced
  `vulnerabilityreports` and `exposedsecretreports` for image CVEs and exposed
  secrets. ExposedSecretReport data can contain matched secret material in
  `report.secrets[].match`; never print or paste its contents into chat, issues,
  or logs. No other Trivy report types are granted.

  For Kyverno migration inspection, the role also allows only `get` and `list` on
  six `admissionregistration.k8s.io` types: `validatingwebhookconfigurations`,
  `mutatingwebhookconfigurations`, `validatingadmissionpolicies`,
  `validatingadmissionpolicybindings`, `mutatingadmissionpolicies`, and
  `mutatingadmissionpolicybindings`. It allows the same verbs on Kyverno policy
  configuration types: `validatingpolicies`, `namespacedvalidatingpolicies`,
  `mutatingpolicies`, `namespacedmutatingpolicies`, `generatingpolicies`,
  `namespacedgeneratingpolicies`, `deletingpolicies`, `namespaceddeletingpolicies`,
  `imagevalidatingpolicies`, `namespacedimagevalidatingpolicies`, and
  `policyexceptions` in `policies.kyverno.io`; and `policyexceptions`,
  `cleanuppolicies`, and `clustercleanuppolicies` in `kyverno.io`. Cluster-scoped
  types are readable cluster-wide, and namespaced types are readable in every
  namespace so migration review can find non-Git policies and exceptions.

  RBAC does not mask fields. These full configuration objects can contain
  credential literals, URLs or headers, policy expressions or templates, and
  personal or approval information in exceptions. Do not print or paste raw
  YAML/JSON, annotations, `managedFields`, last-applied data, or expression,
  template, message, URL, or header values into chat, logs, issues, task cards,
  or attachments, even when those values are extracted from an object. Return
  only the resource types, structures, booleans, statuses, and counts needed for
  the investigation. `updaterequests.kyverno.io` remains excluded because an
  UpdateRequest can retain an admission request's `object`, `oldObject`, and user
  information. Use administrator-produced counts by request type and processing
  state (without request bodies, `oldObject`, `userInfo`, or status messages) as
  the safe aggregate alternative; these counts do not provide payload-level
  UpdateRequest observation or prove equivalent migration coverage. The core
  `replicationcontrollers` resource is also outside this grant and remains an
  explicit observation gap. Kubernetes Secrets, RBAC resources, other unlisted
  CRDs, exec/attach/port-forward/proxy subresources, service-account token issuance,
  and all mutation verbs remain excluded. `kubectl` is installed into an
  ephemeral volume by a checksum-verified init container and is available through
  `PATH`.
- NetworkPolicy denies all ingress and egress by default. Hermes may resolve
  DNS through `kube-system`, make TCP/443 connections only to public IPv4
  addresses, and reach the documented Kubernetes API VIP only on TCP/6443. It
  cannot otherwise access RFC1918, loopback, link-local, shared-address,
  documentation, multicast, or reserved IPv4 ranges. IPv6 egress is denied.
- Internal integration traffic is explicitly limited to the Argo CD server on
  its TCP/80 Service and TCP/8080 Pod ports, and Grafana on its TCP/80 Service
  and TCP/3000 Pod ports. Both ports are required because CNI implementations
  can evaluate NetworkPolicy before or after Service DNAT. The `hermes-webhook` Service is
  `ClusterIP` only and the TCP/8644 ingress policy accepts traffic solely from
  the kube-prometheus-stack Alertmanager selector in `monitoring`; it has no
  Ingress or external Cloudflare route. These resources are inert until the
  corresponding dedicated 1Password credentials and webhook configuration are
  installed. Internal HTTP is a documented interim risk pending encrypted
  east-west traffic in issue #62; NetworkPolicy constrains reachability but
  does not provide transport encryption.
- `networkpolicy-proxmox-api-egress.yaml` additionally permits the Hermes Pod
  to reach one Proxmox VE node (`192.168.6.100/32`) on TCP/8006 and nothing else
  in RFC1918 space. It is inert until a workload in the Pod connects to it.
- `/opt/data` is the only persistent path. It holds Hermes configuration,
  memory, skills, sessions, ChatGPT/Codex OAuth credentials, and the default
  Kanban board (`kanban.db`) with its logs, attachments, and workspaces. It is
  a `ReadWriteOnce` Ceph RBD volume and the Deployment uses `Recreate`; never
  run a second Hermes gateway or a second Kanban dispatcher against this volume.
  A Pod restart terminates an in-flight worker process and loses its transient
  model context, but not its task record: the restarted embedded dispatcher
  detects the dead local PID/claim and requeues the durable card for a bounded
  retry. Workers must commit/push durable code changes and persist handoff
  details to the Kanban card rather than rely on process-local state.
- The `hermes-config` ConfigMap has two roles. An init container copies
  `config.yaml` and `SOUL.md` to the PVC only when each file is absent, while
  the running Hermes container mounts the same ConfigMap read-only as its
  Managed Scope. Every leaf setting in the Git-managed `config.yaml` therefore
  wins over the writable PVC configuration, shell environment, and runtime
  configuration commands. The PVC remains writable for non-managed settings
  and durable state such as OAuth, sessions, memories, skills, cron, logs, and
  the state database.
- The first recovery migration archives the existing files under
  `/opt/data/.hermes-bootstrap-recovery-v1/` before atomically installing the
  Git bootstrap files. A missing or malformed completion marker blocks startup
  rather than guessing whether an interrupted migration is safe to resume.

The official image starts its s6 supervisor as root to prepare `/opt/data` and
then runs Hermes services as UID/GID 10000. The container is not privileged,
cannot escalate privileges, uses the RuntimeDefault seccomp profile, and drops
all Linux capabilities before adding only the capabilities required for that
documented bootstrap. Runtime acceptance must verify that the network-facing
Hermes processes run as UID/GID 10000.

Discord requires explicit user mention in server channels and threads except
for the configured private control channel, never reads historical channel
messages, does not create threads or reactions, never mentions users, roles,
or everyone, and isolates all group and thread sessions per user.
`DISCORD_BOT_TOKEN` and `DISCORD_ALLOWED_USERS` are projected from the
`hermes-discord` 1Password item and must never be copied into Git.

### Discord Kanban visibility

`platform_toolsets.discord` retains the `hermes-cli` tool bundle and adds
`kanban` for normal Discord conversations. Upstream availability and ownership
guards exclude `delegate_task` children; no other platform is opted in. Native
Discord/admin API tools are not enabled by this setting.

The `hermes-config` Managed Scope applies this setting after manual sync; start
a new Discord session to pick it up. Because the Deployment uses `Recreate`,
rollout interrupts an in-flight worker; confirm the Kanban worker queue is idle
before synchronizing. Roll back by reverting this change (including the config
and main image) and manually synchronizing. Runtime tool visibility
and image behavior have not yet been verified.

Run the offline manifest checks with
`python3 apps/hermes/test_kanban_visibility.py -v` (requires PyYAML).
To also test the isolated upstream availability and delegated-child ownership
functions, set `HERMES_SOURCE_DIR` to a local copy of the pinned image's
source. The test harness hashes each required file against the digest this
PR pins before compiling or executing any of it, and rejects a mismatch
instead of running unverified code; it does not fetch or trust the directory
contents itself. Those source checks skip without that variable; they do not
start a gateway, assemble complete model schemas, mutate a board, or test
dispatch.

## Emergency model fallback (OpenRouter)

The primary chat model remains `claude-sonnet-5-5` (Anthropic), and design
Kanban cards remain explicitly pinned to `gpt-6.2-sol` (OpenAI-Codex).
The existing Sonnet / Terra chain is preserved; `xiaomi/mimo-v2.5-pro`
then `z-ai/glm-5.2` are appended as last-resort OpenRouter routes.
Luna delegation, cron, and auxiliary models are unchanged.

**Important:** Hermes uses one global `fallback_providers` list for main
conversation and eligible Kanban workers. It does not implement distinct
per-card fallback chains here: an explicitly pinned Sol card may encounter
other fallback entries before GLM, and a conversation may encounter GLM
after MiMo. No primary model is proactively replaced.

Before syncing, ensure the **separate** 1Password item for OpenRouter
(`2ewpahtrvnvddxf76zqhtzpn7e`) contains the `token` field.
`onepassworditem-openrouter.yaml` references that item in the same vault
as the existing Hermes secrets and creates the Kubernetes Secret
`hermes-openrouter`. The Hermes container receives its `token` key as the
`OPENROUTER_API_KEY` environment variable through `secretKeyRef`.
The original `hermes-discord` OnePasswordItem, item ID, Secret, and both
Discord key references remain unchanged. No secret values are committed.

Because Hermes uses `Recreate` on a persistent single-writer PVC, do not
manually synchronize while a Kanban worker is active. Before syncing the
Deployment, synchronize the new `hermes-openrouter` OnePasswordItem and
verify that its `token` field has been synchronized without displaying it:

```sh
kubectl -n hermes get secret hermes-openrouter -o json |
  jq -e '.data.token | type == "string" and length > 0'
```

This returns only `true` when the encoded token is nonempty; it does not
print the key. After a manual Argo CD sync, verify the main container is
Ready and test the OpenRouter fallback with a harmless request. Do not
intentionally exhaust a production provider to trigger failover.
A Pod restart is required to pick up a rotated key injected as an
environment variable.

Rollback: revert the change and manually sync after workers are idle.
The original Discord Secret and the new 1Password item remain intact.
Remove the new `hermes-openrouter` Secret/OnePasswordItem separately if
no longer needed.

## Coding and infrastructure orchestration

The default interactive parent is Claude Sonnet 5.5 / Anthropic at Medium effort,
with GPT-6.1 Terra / OpenAI-Codex as its conversation fallback. It owns the user
conversation and can define the task scope, acceptance criteria,
and validation. Use a Kanban card routed to GPT-6.2 Sol / OpenAI-Codex when a
requirement is ambiguous, an architecture or risk decision is unresolved, or
failure diagnosis requires judgment. Do not spend Sol on routine implementation
after that contract is clear; use Luna for specified execution. Escalate to Sol
when acceptance criteria conflict, requirements are missing, a security boundary
or migration is involved, a Terraform plan is unexpectedly broad, multiple
Kubernetes networking/storage/auth layers are affected, or retries have become
unexplained trial and error.

Delegated children default to GPT-6 Luna at XHigh effort with OpenAI/Codex
Priority Processing and have an explicit Claude Sonnet 5.5 fallback. The
`cron.model` and `cron.model_provider` defaults remain GPT-6 Luna / OpenAI-Codex
at XHigh and Standard processing; `delegation.request_overrides` does not apply
to that scheduler. Cron jobs without individual route pins inherit the top-level
fallback chain; individually pinned jobs do not. Kanban cards
select their model individually: use GPT-6 Luna / OpenAI-Codex for decided
execution and GPT-6.2 Sol / OpenAI-Codex for unresolved decisions. Kanban workers
run at Standard processing. A card without an explicit model override uses the
Sonnet / Anthropic profile default, not Luna. The top-level fallback chain
applies to Kanban CLI workers; an OpenAI-routed card can fall back to Sonnet
or Terra when eligible. A Sol card therefore specifies its primary model, not a
Sol-only execution guarantee. Luna implements
already-decided features and bug fixes, makes targeted Terraform/Ansible/manifest
changes, writes tests and documentation, investigates bounded questions, and
runs mechanical validation. It must not choose a specification, architecture,
priority, or acceptable risk. Each handoff must state the objective, context,
constraints, non-goals, likely files, dependencies, acceptance criteria, exact
validation commands, risk level, and the condition that requires escalation
rather than a guess.

The durable Kanban dispatcher admits at most six concurrent workers, including
six assigned to the same profile. The planner classifies each card before
creation: a decision-free, testable execution card uses `gpt-6-luna`; an
ambiguous requirement, cross-layer architecture decision, unexplained failure,
or high-risk judgment card uses `gpt-6.2-sol`. Complexity alone does not require
Sol if the contract is already decided. A short card may still require Sol if
it makes a security or migration decision. Sol separates the dependencies and
ownership, then creates decision-free Luna implementation cards. Sol also
reviews high-risk results. When Sol concludes that a decision is too hard for
itself, it writes a self-contained card (background, options considered and
rejected, constraints, evidence, the decision requested) pinned to
`gpt-6.3-astra` / `openai-codex`, which runs at Low reasoning effort through
`agent.reasoning_overrides`. Astra returns a decision only; implementation goes
to Luna. Astra is never selected by the dispatcher or by a blocked-card retry.
There is no GPT-6.2 Luna, so execution stays on `gpt-6-luna`.

Set the selected exact `model` and `provider: openai-codex` on *every* card
when using `kanban_create` (or `--model` / `--provider` via the CLI). Include a
short selection rationale in its body. For existing blocked/todo/ready cards,
inspect and correct a stale model override before unblocking or dispatching.
The dispatcher does not infer difficulty from the title or body: it uses the
persisted override and otherwise falls back to the profile default (Sonnet).
This is classification by the planning agent at card creation, not a universal
automatic classifier for externally created cards. The committed `SOUL.md` is
the policy reference, but bootstrap does not overwrite a pre-existing PVC
`/opt/data/SOUL.md`: apply and read back policy changes on the live PVC as a
separate operational step, without replacing unrelated user-authored content.
The current live policy was updated alongside this change. A Git sync alone
will not activate later SOUL edits. Cards that write the same
file or external state remain serial. Workers report changed files, exact
validation results, remaining risks, and blockers; Sol reads that evidence
before integrating, retrying, or changing scope.

A typical issue uses a Sol planning/judgment card only when requirements or risk
remain unresolved, up to six independent Luna workers after the contract is
clear, and a validation/review card. Sol performs the final decision review for
high-risk IAM/RBAC, authentication/authorization, NetworkPolicy/firewall/routing,
secrets, database migrations, destructive Terraform potential, control-plane,
or production changes. Trust acceptance criteria, mechanical validation, diff
review, and LLM review in that order.

Discord progress visibility is enabled through interim assistant messages and
accumulated tool-progress updates. Background delegation completion and failure
notices should return to the originating thread automatically. Use `/agents`
to inspect an in-flight delegation (child activity, tool, and elapsed work),
and `/verbose` to toggle detailed gateway progress when needed. `tool_progress`
reports only a newly encountered tool type and is intentionally accumulated
into one update rather than emitting one Discord message per tool call. Tool
previews are capped at 160 characters to limit information exposure in Discord.

The `hermes-config` ConfigMap is mounted as Hermes Managed Scope at
`/etc/hermes-managed` through the deployment-owned `HERMES_MANAGED_DIR` value.
The mounted files are read-only and must remain inaccessible for mutation by
the Hermes runtime. Git-managed configuration leaves therefore remain effective
even when a writable PVC `config.yaml` contains different values. This is a
key-level policy overlay, not a hard sandbox: do not depend on it to stop a
process with Kubernetes-level authority from changing its own environment or
mounts.

## Command approvals

Managed Scope pins `approvals.mode: "off"` (quoted: an unquoted `off` is a YAML
boolean). No command asks for confirmation. `approvals.cron_mode`,
`single_query_mode` and `unattended_mode` are `approve`, so cron jobs, Kanban
workers and other unattended runs are not refused either. There is no guardian
model and no approval prompt. `approvals.timeout` is not set, so the 300-second
default applies to any prompt a surface still raises. `mcp_reload_confirm` and
`destructive_slash_confirm` are `false`, and the Proxmox MCP entry uses
`trust: full`, so `/reload-mcp`, `/new`, `/reset`, `/undo` and MCP tool calls
do not ask either.

`memory.write_approval: false` is pinned too, so memory writes are applied
directly instead of being staged under `pending/memory/` for review. Skill
writes are ungated by default.

`approvals.deny` is the only rule-based gate that remains. The runtime
evaluates it before the bypass, without a model or a person, and a match is a
refusal, not a prompt:

- local `git commit`, `push`, `rebase`, `merge`, `tag`, `cherry-pick` and `am`,
  also with leading git options (`git -C <dir> commit`);
- `gh pr merge --admin`, which bypasses branch protection.

Commits are created with `/opt/hermes-tools/github-commit-staged` and
`github-update-branch-staged`. Ordinary `gh pr merge` is allowed; GitHub branch
protection decides whether it proceeds. Globs are matched per shell command
word, so quoted prose such as `echo "git commit"` is not blocked. The runtime
also keeps its own unconditional floors: hardline catastrophic commands and
deletion of the interpreter this runtime boots from.

Accepted risk: with approvals off, nothing reviews exfiltration, credential
reads, mass deletion, or edits to the agent's own state. The deny globs, the
read-only managed overlay, and Kubernetes RBAC and NetworkPolicy are the only
limits.

`approval-floor-fixtures.json` lists commands that a deny glob must block
(`floor: true`) and commands that must pass through. Run from the repository
root with an interpreter that has PyYAML; commands are never executed:

```bash
git diff --check
python3 apps/hermes/validate-approval-floors.py --runtime /opt/hermes
```

The validator checks the approval keys, every fixture against the glob matcher,
the byte-exact rendered ConfigMap and the Deployment's reference to it.
Activation requires manual Argo CD synchronization. Do not synchronize while
Kanban workers are running: the changed ConfigMap name causes a `Recreate` rollout.
To restore reviewed approvals, revert this change through Git and synchronize.

## Webapp

`https://hermes.sora-lab.dev` serves the Hermes Webapp, which the Desktop and
Mobile apps, the browser workspace and the credential vault use. A request must
pass two independent gates:

1. Cloudflare Access admits the user at the edge (group
   `app:cloudflare:resource:hermes:access`, defined in
   `terraform/cloudflare/zero_trust_access.tf`).
2. The gateway's own sign-in requires an Authentik login for the public PKCE
   client `hermes-webapp` (group `app:hermes:user`, defined in the Authentik
   Blueprint). The client has no secret, so no Secret item is needed.

The path is Cloudflare Tunnel → `hermes-webapp` Service (9120) → gateway. The
`allow-webapp-ingress` NetworkPolicy and the matching Cilium policies allow
port 9120 only from the tunnel connector, which is why the gateway can trust
forwarded headers from the Pod CIDR (`dashboard.trusted_proxies`).

The settings live in the managed `config.yaml`, so they cannot drift.

Prerequisites before merging, in this order:

1. The Authentik Blueprint with the `hermes` provider and application is applied.
2. The Cloudflare Access application for `hermes.sora-lab.dev` is applied.
3. Merging the Hermes change restarts the Pod and starts the listener. Check
   `hermes webapp --status` afterwards; without a working sign-in provider the
   gateway refuses to serve the Webapp.

Everyone who signs in acts as the single Hermes owner, so keep
`app:hermes:user` limited to that owner.

## Google OAuth broker

The `hermes` Argo CD Application deploys the Google OAuth broker from a
digest-pinned OCI Helm chart and its values in
`apps/hermes/google-oauth-broker/values.yaml`. The previous standalone
`google-oauth-broker` Application is no longer used. Hermes owns the broker's
namespace-scoped Cilium policy; the Cloudflare tunnel policy remains in the
`cilium-policies` Application because it targets a different namespace.

The broker stores OAuth tokens and authorization state in
`google-oauth-broker-state`. This Secret is not a Git manifest. Broker v0.2.0
creates it at startup and sets the `google-oauth-broker` Deployment as its
Kubernetes owner. The Hermes Deployment does not mount the state Secret or the
client credentials. The broker ServiceAccount can create Secrets in the
`hermes` namespace; Kubernetes RBAC cannot limit `create` with
`resourceNames`. `get` and `update` remain limited to the named state Secret.
The client credentials continue to come from the existing
`hermes-google-oauth-client` 1Password item.

The broker requests only `gmail.readonly` and `calendar.readonly`; Calendar and
Gmail writes are not supported. The public callback is
`https://google-oauth.sora-lab.dev/oauth/callback`; the internal API is
available at
`http://google-oauth-broker-internal.hermes.svc.cluster.local:8792`.

The CLI commands `status`, `start`, `calendar-list`, `calendar-events`,
`gmail-list`, and `gmail-get` use the broker. `start` returns a browser
authorization URL. Complete consent in the browser and let Google redirect to
the broker's HTTPS callback; do not paste callback URLs or authorization codes
into chat or a command. The read commands use only the fixed Google APIs. The
access token stays in process memory and is not written to a file, printed by
the CLI, or included in client logs. A Google API `401` triggers one forced
broker refresh and one retry; other failures are not retried. Calendar event
timestamps must be timezone-aware ISO 8601 values. Gmail message bodies are
capped at 16 KiB.

### Reauthorization after moving the Application

The old Application has no resources finalizer. Removing it from `installs/` removes
its Application object without cascading deletion of its resources. The old app's
`Prune=false,Delete=false` annotations also prevent normal resource pruning, so the
previous state Secret can remain with stale Argo tracking metadata.

Before resetting state, confirm that the old Application is gone, the `hermes`
Application has reconciled the new desired revision, and the broker Deployment
has observed its current generation:

```sh
kubectl -n argocd get application google-oauth-broker --ignore-not-found
kubectl -n argocd get application hermes -o jsonpath='{.status.sync.status}{" "}{.status.health.status}{"\n"}'
kubectl -n hermes get deployment google-oauth-broker -o jsonpath='{.metadata.generation}{" "}{.status.observedGeneration}{"\n"}'
```

The first command must return no Application. `hermes` must report `Synced`, and
the Deployment's generation and observed generation must match. Do not delete the
state Secret until all three conditions hold.

Delete the old state Secret if it exists, restart the broker, wait for the rollout,
and confirm the Ingress:

```sh
kubectl -n hermes delete secret google-oauth-broker-state --ignore-not-found
kubectl -n hermes rollout restart deployment/google-oauth-broker
kubectl -n hermes rollout status deployment/google-oauth-broker --timeout=180s
kubectl -n hermes get ingress google-oauth-broker -o wide
```

Broker v0.2.0 creates the state Secret only during startup. If the Secret is lost
while the broker is running, the broker does not recreate it until it restarts.
The explicit restart returns the broker to its Secret-creation path, including when
the old Secret was already absent. The broker creates an empty Secret owned by its
Deployment; if stale ownership on an existing Secret prevented startup, deletion
and restart allow the broker to create the replacement. This destroys the stored
OAuth state, so Google authorization must be completed again. From the Hermes
container, run `google-secretary-auth start`, finish the browser flow, then verify
`google-secretary-auth status`, `google-secretary-auth calendar-list`, and
`google-secretary-auth gmail-list --limit 1`. Deleting the broker Deployment with
cascading deletion also removes the state Secret; reauthorization is then required.

## Vikunja task adapter

Hermes manages Vikunja tasks through a loopback-only adapter sidecar. The
adapter is the sole bearer-token consumer: it receives the `token` field from
the 1Password-managed `hermes-vikunja` Secret as a read-only file at
`/var/run/vikunja-api/token`; the Hermes container never mounts that Secret.

The 1Password item must contain the `token` field before this application is
synchronized. The minimum route grants for this adapter are projects
`read_all`; tasks `read_all`, `read_one`, `create`, and `update`; labels
`read_all`; `tasks_labels` `create` and `delete`; and `tasks_relations`
`create` and `delete`. Existing permission evidence is user-reported, not a
live write test; it reports extra grants and an unknown expiry. Do not read or
print the token, infer that extra grants authorize broader assistant actions,
or rotate/change grants as part of this static implementation. Confirm effective
grants and expiry as separate operator prerequisites before runtime activation.

The bounded `vikunja-tasks` client is mounted read-only at
`/opt/hermes-tools/vikunja-tasks`. It talks only to the local adapter, which
binds `127.0.0.1:8791`, hard-codes
`https://vikunja.akatuki-host.com/api/v1` as its upstream, and rejects upstream
redirects. Read commands cover projects, tasks, and the label catalog. The only
write operations are task creation; title, description, priority, date, and
reminder updates; label association add/remove; and task relation add/remove.
Task/project deletion, completion/reopen, movement, duplicate, assignees,
comments, attachments, bulk operations, and label catalog CRUD are not exposed,
even if the token has those grants. Omitted update fields are preserved; each
mutation is serialized and must pass a fresh readback before success is returned.
Relation changes verify both tasks and the inverse relation. Timeout or mismatch
is reported as unknown/applied-unverified without retry or compensation; create
is not idempotent. The adapter cannot prevent concurrent edits from the Vikunja
UI, so read-modify-write can still lose an external update.

`write-enable-policy.md` is a dormant operator conversation draft. It is not in
the Kustomization, deployed configuration, Hermes Managed Scope, Cron, or runtime
skills. Existing scheduled workflows remain read-only. Source changes, fixture
success, and ConfigMap changes do not activate writes or prove live token
permissions; activation requires a separately approved and verified runtime
procedure.

This adapter is deliberately retained on API v1 for the Vikunja 2.6.0 upgrade:
v1 remains supported throughout the 2.x series. API v2 has different paths,
verbs, query names, pagination envelopes, and error semantics, so it requires
a separately reviewed adapter migration rather than an unsafe path-prefix
replacement. Plan that migration before Vikunja 3.0, when upstream intends to
deprecate v1. Do not add a v1/v2 fallback because it could conceal a partial
upgrade.

The sidecar's readiness probe calls `/ready`, which makes a value-free
authenticated `GET /api/v1/projects` probe. This uses the same least-privilege
project-read permission required by the adapter's normal task workflow; it does
not require access to the user-management route. The adapter is bound to
loopback and is not exposed through a Service or NetworkPolicy. Fixture tests
use synthetic data and ephemeral fake servers only; they do not make live write
requests or establish production write capability. The existing public TCP/443
egress policy covers the public Vikunja URL; no private-network rule is added.

Rollback: revert the adapter change, synchronize Hermes, and confirm the
Deployment has recreated its Pod. Generated ConfigMap names carry a content
hash, so every script change renames its ConfigMap and forces a rollout without
a manually maintained annotation. Do not treat a ConfigMap-only sync as proof that running code
changed. Rollback stops new Vikunja operations but preserves all Vikunja data
and the 1Password item.

## GitHub App automation

Hermes is intended to make repository changes through GitHub rather than by
mutating the Kubernetes desired state directly. The GitHub App credentials are
stored in a 1Password item named `hermes-github-app` in the same vault used by
Hermes. Before synchronization, create that item with these exact fields:

- `appId`: the numeric GitHub App ID (not the Client ID).
- `installationId`: the installation ID for the App installation that contains
  the repositories Hermes may operate on.
- `privateKey`: the PEM-encoded GitHub App private key.

The private key is mounted only into the `github-token-broker` container.
Hermes never receives it. The broker signs a short-lived JWT whose `iss` claim
is the numeric App ID, mints an installation access token, writes the token to
a memory-backed `emptyDir`, and refreshes it ten minutes before expiry. A
refresh failure leaves the previous token in place and retries once per minute.
The token volume is read-only in the Hermes container.

The init container installs a pinned, checksum-verified GitHub CLI v2.100.0
into an ephemeral volume. No custom container registry is required. The
immutable ConfigMap provides these commands to Hermes:

- `gh`: wraps GitHub CLI and reads the current installation token on every
  invocation. Use it for Issues, pull requests, checks, comments, and API
  queries.
- `git-credential-hermes`: is configured automatically for HTTPS GitHub
  remotes and reads the current token on every credential request.
- `github-commit-staged <headline> [body]`: converts the current staged Git
  index into one GraphQL `createCommitOnBranch` operation. It refuses the
  repository default branch, uses `expectedHeadOid` for optimistic locking,
  and accepts only regular `100644` files because the GraphQL file-change API
  cannot preserve executable, symlink, or submodule modes. GitHub creates the
  commit, so supported commits are GitHub-signed and shown as Verified.
- `github-update-branch-staged [--dry-run] <second-parent-ref> <headline> [body]`:
  brings the default branch into a pull-request work branch after the
  conflicts have been resolved locally and the complete resolved tree is
  staged. GraphQL `createCommitOnBranch` cannot create a two-parent commit, so
  this helper uploads only the staged differences from the second parent as
  Git blobs and a tree, then creates the commit through the Git data API with
  the work branch head and the second parent as parents. No author or
  committer is supplied, so GitHub signs it as the App installation. The
  helper requires the local and remote work-branch heads to match, the second
  parent to be an ancestor of the default branch, no unmerged index entries,
  the remote tree to equal the staged tree, and the new commit to be
  Verified. It then fast-forwards the work branch without force and aligns
  local `HEAD` with `git reset --mixed`. It refuses the default branch and
  regular-file modes other than `100644` and `100755`. `--dry-run` creates
  and verifies the commit objects but does not move the branch. This is not a
  pull-request merge and grants no approval-policy exception.

The intended autonomous flow is: fetch or clone the repository, create or
checkout a non-default work branch, edit and validate files, `git add` the
chosen changes, call `github-commit-staged`, then use `gh` to create or update
a pull request and to read/respond to its discussion. Do not put a long-lived
GitHub token in Hermes configuration. The default branch should be protected
so desired-state changes require a pull request; the App itself does not need a
per-commit approval gate.

Recommended initial GitHub App repository permissions are `Contents: Read &
write`, `Pull requests: Read & write`, `Issues: Read & write`, `Checks: Read`,
`Actions: Read`, and `Commit statuses: Read`. Keep `Administration` and
`Workflows` disabled unless a later use case explicitly requires them, and
install the App only on repositories Hermes should control.

## Argo CD and Grafana integration bootstrap

The repository creates a non-interactive local Argo CD account named `hermes`
with only the `apiKey` capability. It is assigned an observation role for all
Applications and can sync and retrieve logs for all Applications. It cannot use
Application overrides, resource actions, exec, or any Argo CD administrative
API. Do not assign it to human Authentik groups or reuse an administrator token.

Provision separate 1Password items and project them as read-only Kubernetes
Secrets: an Argo CD `apiKey` token and a Grafana Viewer service-account token.
The `hermes-argocd` and `hermes-grafana` items are reconciled by the 1Password
operator and injected only into the Hermes container as
`ARGOCD_AUTH_TOKEN` and `GRAFANA_SERVICE_ACCOUNT_TOKEN`; their values must
never be printed, committed, or copied into Hermes configuration.

The Deployment installs the checksum-verified Argo CD CLI version matching the
in-cluster Argo CD server. Use it only with the internal server and plaintext
transport parameters: `argocd --server "$ARGOCD_SERVER" --plaintext --grpc-web
app list`, `app get <name>`, `app logs <name>`, and—only after an explicit
operator request—`app sync <name>`. The API token is read automatically from
`ARGOCD_AUTH_TOKEN`; do not pass it as a command-line flag.

`grafana-read` is a repository-managed, read-only wrapper for the Grafana HTTP
API. It permits only `whoami`, `datasources`, `search [query]`, `dashboard
<uid>`, and `alert-rules`; it has no arbitrary-path or mutation mode. It uses
the service-account token internally and never prints it. Grafana configuration
changes remain GitHub PR → review → Argo CD reconciliation.

Alertmanager-to-Hermes webhook delivery remains disabled. Hermes requires HMAC
validation for webhook payloads, while Alertmanager has no native HMAC-signing
mechanism. Do not expose TCP/8644 via an Ingress. Revisit this only after the
planned encrypted east-west service-traffic layer is available.

## Proxmox VE read-only credential

Hermes is given a read-only Proxmox VE identity for troubleshooting. Provision it
on a cluster node (any node; ACLs are cluster-wide):

```sh
pveum user add Hermes@pve --comment "Hermes read-only troubleshooting"
pveum role add HermesSyslog --privs Sys.Syslog
pveum acl modify / --users Hermes@pve --roles PVEAuditor
pveum acl modify /nodes --users Hermes@pve --roles HermesSyslog
pveum user token add Hermes@pve hermes --privsep 0 --expire <epoch-seconds>
pveum user permissions Hermes@pve
```

The token has no privilege separation (`--privsep 0`), so it carries exactly the
user's permissions and only the user's ACLs are managed; a separated token
would need every ACL duplicated on the token. The user is therefore the
permission boundary: the last command must list only `*.Audit` privileges and
`Sys.Syslog`, and nothing else may be granted to this user. `PVEAuditor` does
not include `Sys.Syslog`, which is why the `HermesSyslog` role is added on
`/nodes`. Set an expiry and rotate the token before it lapses. The token value
is shown once; enter it directly into 1Password and never into chat, Git, or
Hermes configuration.

`onepassworditem-proxmox.yaml` projects the 1Password item `hermes-proxmox`
(referenced by item ID, in the same vault as the other Hermes items) into the Secret
`hermes-proxmox`. The item must contain the fields `user` (`Hermes@pve`),
`tokenName` (`hermes`) and `tokenValue`. The Secret is consumed by the existing
`proxmox-mcp` sidecar and the independent `hermes-proxmox-mcp` Deployment; it is
not injected into the Hermes container. Create the item before this configuration
is synchronized: missing `secretKeyRef` keys prevent the consumer from starting.

`proxmox/pve-root-ca.pem` is the public cluster CA (`/etc/pve/pve-root-ca.pem`,
subject `O=PVE Cluster Manager CA`, valid until 2035-11-24, SHA-256
`7E:04:F9:68:DE:4C:32:F1:09:EA:9A:95:B5:5E:EC:E4:D1:BF:3E:C4:36:2E:C0:BF:5B:A7:02:0F:CB:CA:F2:34`).
It contains no private key and is published as the `hermes-proxmox-ca`
ConfigMap, so TLS to the Proxmox API is verified instead of skipped.

## Proxmox VE MCP server

The existing `proxmox-mcp` sidecar remains in the Hermes Pod while the
independent `hermes-proxmox-mcp` Deployment is introduced. The sidecar listens on
`127.0.0.1:8811`; the independent server listens on `0.0.0.0:8811` behind the
ClusterIP Service `hermes-proxmox-mcp` on port 8811. Until Hermes is switched in
a separate change, `config.yaml` continues to use the sidecar's loopback URL.
Both servers use the open-source
[`ry-ops/proxmox-mcp-server`](https://github.com/ry-ops/proxmox-mcp-server)
image, pinned by tag and digest.

The independent Deployment reads the Proxmox API credentials from the existing
`hermes-proxmox` Secret. It also requires a separate MCP Bearer token from the
`hermes-proxmox-mcp-auth` OnePasswordItem, in a Password field labelled `token`.
The server maps this token to the `read` role using `MCP_AUTH_TOKENS`; this is
not the Proxmox API token. `/mcp` requires Bearer authentication, while
`/healthz` remains unauthenticated so Kubernetes probes check process health
only. `operator.1password.io/auto-restart: "false"` prevents token changes from
silently restarting consumers.

After this configuration is merged, create a 64-character lowercase-hex value
with `openssl rand -hex 32` on a trusted local terminal and save it in the
Password field labelled `token` of the `hermes-proxmox-mcp-auth` item. Do not
paste the value into chat, Git, logs, or CI output. Until the item contains this
field and the operator has synchronized it, the independent Deployment cannot
start and the Hermes Application may report it unhealthy; the existing Hermes
sidecar continues to serve its current configuration. Do not treat this
expected provisioning interval as successful runtime verification.

The NetworkPolicies allow TCP/8811 from Hermes Pods to the independent MCP and
from the selected Hermes Pods to the MCP Pod. The MCP Pod can reach only
`192.168.6.100/32` on TCP/8006 for the Proxmox API; DNS is allowed by the shared
Cilium policy. Kubernetes NetworkPolicy is Pod-scoped, not container-scoped, so
any container in the Hermes Pod can establish a TCP connection to the MCP
Service. Bearer authentication is still required; after the later Hermes
cutover, only the Hermes container receives the Bearer token environment
variable.

The Hermes-to-MCP Service uses plain HTTP. Its `Authorization: Bearer` header
is therefore not encrypted at the application layer on this hop. NetworkPolicy
restricts reachability but does not encrypt traffic. A design-time check of the
live Cilium ConfigMap observed `enable-wireguard=true`; that was a point-in-time
configuration observation, not a verification of current operation or encryption
on every path. Actual packet encryption, all traffic paths, and same-node
communication were not tested. Cilium/WireGuard does not establish end-to-end
TLS between the Hermes client and MCP server and is not a substitute for that
guarantee. This is separate from the MCP-to-Proxmox API connection, whose TLS is
verified against `hermes-proxmox-ca`; that TLS does not protect the Hermes-to-MCP
hop. Keep the Service internal and within the current Hermes-only policy. Public
exposure, external clients, or any use requiring TLS needs a separate design
before expanding this boundary.

- `PROXMOX_READ_ONLY=true` makes the server advertise only read tools and refuse
  every non-GET request in its HTTP client. The `PVEAuditor` ACL is the real
  boundary: Proxmox itself refuses writes, guest-agent commands and console
  tickets. The server flag is a second lock, not a substitute.
- `trust: full` in the Hermes MCP entry keeps every tool callable without an
  approval prompt. The read-only server flag and ACL above remain the boundary.
- Hermes' Tool Search defers MCP tools automatically, so the ~150 read tool
  schemas are not sent on every turn; the model discovers them with
  `tool_search`. No Hermes upgrade or `lazy` setting is involved.
- TLS to the node is verified against `hermes-proxmox-ca`. The node certificate
  names `node1.pve.internal` (and `192.168.5.112`) but not `192.168.6.100`, and
  the name is not in cluster DNS, so both MCP Pods map `node1.pve.internal` to
  `192.168.6.100` with `hostAliases` and use that name in `PROXMOX_HOST`. The
  sidecar's egress is allowed by `networkpolicy-proxmox-api-egress.yaml`; the
  independent Deployment uses `allow-proxmox-mcp-api-egress`. If the node is
  down, update the alias, `PROXMOX_HOST`, and the corresponding egress CIDR
  together. The node certificate is renewed by Proxmox; the CA is valid until
  2035.
- Read node logs with `get_node_journal` and always bound the query: pass
  `lastentries` or a `since`/`until` range, and a small count first. Do not use
  `get_node_syslog`: it timed out after 30 s on this cluster even with a small
  `limit`, while `get_node_journal` answered immediately. Unbounded queries return large, mostly
  irrelevant output into the model context.
- Probes check only that the server process answers `/healthz`. An expired or
  revoked token surfaces as tool errors, not as a NotReady Pod.
- Updating the image is a normal digest-bump PR. Re-check that the release still
  honours `PROXMOX_READ_ONLY` before merging.

### Independent MCP verification

The checks below are a split validation, not an authenticated Hermes-to-Service
end-to-end test. The HTTP checks originate in the Hermes container and reach
the Service: `/healthz` must return HTTP 200, and an unauthenticated `/mcp`
request must return HTTP 401. The authenticated smoke test runs inside the MCP
container against its loopback listener, with the Service FQDN as the Host
header; it checks initialization, the read-only tool catalogue, and a real
`list_nodes` call. Together these checks do not prove that Hermes's configured
Bearer client can authenticate through the Service. This live validation has
not yet been performed and remains an operator gate before Hermes is switched.

Before the independent MCP is applied, record the Hermes Pod UID and start time:

```sh
kubectl -n hermes get pods -l app.kubernetes.io/name=hermes \
  -o custom-columns='NAME:.metadata.name,UID:.metadata.uid,START:.status.startTime'
```

After the OnePasswordItem has synchronized, confirm its status and Secret
metadata without reading Secret data, then wait for the new Deployment:

```sh
kubectl -n hermes get onepassworditem hermes-proxmox-mcp-auth \
  -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}{"\n"}'
kubectl -n hermes get secret hermes-proxmox-mcp-auth \
  -o jsonpath='{.metadata.name}{" "}{.metadata.resourceVersion}{" "}{.metadata.annotations.operator\.1password\.io/auto-restart}{"\n"}'
kubectl -n hermes rollout status deployment/hermes-proxmox-mcp --timeout=180s
```

From the existing Hermes container, verify the Service health endpoint returns
HTTP 200 and an unauthenticated MCP request is rejected with HTTP 401. Neither
command reads or prints a token:

```sh
kubectl -n hermes exec deployment/hermes -c hermes -- \
  curl --silent --output /dev/null --write-out '%{http_code}\n' --max-time 5 \
  http://hermes-proxmox-mcp.hermes.svc.cluster.local:8811/healthz
kubectl -n hermes exec deployment/hermes -c hermes -- \
  curl --silent --output /dev/null --write-out '%{http_code}\n' --max-time 5 \
  -H 'Content-Type: application/json' -d '{}' \
  http://hermes-proxmox-mcp.hermes.svc.cluster.local:8811/mcp
```

From the repository root, run the authenticated MCP smoke test inside the MCP
container. It uses the token already injected there, checks initialization, the
read-only tool catalogue, and a real `list_nodes` call, and prints only a result
summary:

```sh
kubectl -n hermes exec -i deployment/hermes-proxmox-mcp -c proxmox-mcp -- \
  python - < apps/hermes/proxmox/smoke-http-auth.py
```

Compare the Hermes Pod UID and start time with the baseline. A rejected Host,
failed initialization, or failed read is a stop condition. Token rotation requires
a planned maintenance window: update the 1Password `token` field, wait for
synchronization, then explicitly restart the MCP Deployment. After Hermes is
switched to the independent server, restart Hermes as well. Do not edit the
generated Kubernetes Secret directly.

### Hermes cutover

Do not start the cutover until independent MCP verification succeeds, the
cutover change has passed independent review, and the user has selected a
worker-idle window and explicitly authorized the Hermes restart. Plan for 2–5
minutes of interruption; PVC detachment or init-container downloads may extend
that time. These are future operational gates, not authorization to merge,
synchronize, or restart from this change.

After the separately reviewed cutover change is applied in the approved window:

1. Run `kubectl -n hermes rollout status deployment/hermes --timeout=600s` and
   confirm that the Deployment remains at one replica with the `Recreate`
   strategy. After the sidecar is removed, the single Hermes Pod must report
   `4/4 containers Ready` (the normal container count drops from five to four).
2. In a new Hermes session, run `hermes mcp test proxmox`, use Tool Search to
   discover the Proxmox tools, and confirm a real read with `list_nodes` or
   `get_node_status`.
3. Confirm the old `allow-proxmox-api-egress` policy is absent and that the
   Hermes, independent MCP, and Google OAuth broker components are healthy.
4. Mark the cutover complete only after every check above succeeds.

If a cutover check fails, stop. Only with the user's authorization, use a
revert PR to restore the old sidecar, loopback URL, and Proxmox API egress
NetworkPolicy together. Keep the independent MCP Deployment, its dedicated
Secret, the Proxmox CA, and the existing Proxmox API credential item. Never
bypass MCP authentication with `ALLOW_NO_AUTH` during recovery.

## Context7 documentation lookup

`mcp_servers.context7` in `config.yaml` connects Hermes to the hosted
Context7 MCP server (`https://mcp.context7.com/mcp`). It exposes two read-only
tools, `resolve-library-id` and `query-docs`, that return current,
version-specific library documentation. The server is `trust: untrusted` with
sampling disabled, because the returned text is community-sourced.

The deployed Hermes defers every MCP tool behind `tool_search`; there is no
per-server switch to keep them always visible. `SOUL.md` therefore tells the
agent to search for `context7` before concluding the capability is missing.

`onepassworditem-context7.yaml` projects the 1Password item (referenced by ID,
in the same vault as the other Hermes items) into the Secret `hermes-context7`.
The item must contain a field named `CONTEXT7_API_KEY`; the API key only raises
rate limits. The Secret is exposed to the agent container as the environment
variable of the same name and referenced from the header as
`${env:CONTEXT7_API_KEY}`, so the key never enters Git. Create the field before
this change is synchronized: a missing key leaves the whole Pod in
`CreateContainerConfigError`.

Egress to `mcp.context7.com` uses the existing public-HTTPS policy.

## Japanese fonts and mise

Two init containers prepare the agent's runtime before it starts. Both run as
the unprivileged `hermes` user (10000) with a read-only root filesystem, and
both download from GitHub over the existing public-HTTPS egress policy.

- `install-noto-cjk-fonts` downloads Noto Sans CJK JP (Regular and Bold,
  `notofonts/noto-cjk` tag `Sans2.004`) into
  `/opt/data/home/.local/share/fonts/noto-cjk`, where fontconfig finds them
  through `$HOME`. Each file is pinned by SHA-256 and skipped when it is already
  present and matches.
- `install-mise` installs a SHA-256 pinned `mise` binary into the `mise-bin`
  emptyDir (`/opt/mise-bin`), then runs `mise install`.

The global mise config is `MISE_GLOBAL_CONFIG_FILE`
(`/opt/data/home/.config/mise/config.toml`) on the data volume. Git holds no
copy of it: the agent creates and edits it with `mise use -g`. `install-mise`
always sets up the binary and the directories, and runs `mise install` only when
the file already exists. Tools, cache and state live under
`/opt/data/home/.local/share/mise`, `.cache/mise` and `.local/state/mise`, so
they survive Pod restarts, and the next start reinstalls whatever the file lists
(for example after the data volume is restored). `/opt/mise-bin` and the mise
shims directory are on the agent's `PATH` after the image directories, so mise
only supplies tools the image lacks.

A failing `mise install` is logged as a warning and does not fail the init
container. The editable config is what the agent would use to repair itself, so
a bad entry must not keep the Pod from starting. A failed font or mise download,
or a checksum mismatch, does fail the Pod start, like the other tool installers.

To bump a pin, change the version and SHA-256 in the init script. Renovate does
not track these values.

## PVC backup

`hermes-data` (`/opt/data`: configuration, sessions in `state.db`, skills,
memory, OAuth credentials) is backed up by a VolSync `ReplicationSource`
(`volsync.yaml`) using the same method as the other stateful applications in
this repository: a Ceph RBD `VolumeSnapshot` is cloned and uploaded by restic
to a Backblaze B2 repository.

- Schedule: every 6 hours at minute 30. Retention: 7 daily, 5 weekly and
  6 monthly snapshots; the repository is pruned every 7 days.
- The snapshot is crash-consistent, not application-consistent. SQLite files
  (`state.db`) are recovered through their journal on the next start, as after
  a Pod crash. Writes made between the last snapshot and a failure are lost.
- The restic repository credentials come from the `volsync-restic-hermes-data`
  Secret, generated by the 1Password operator from the item referenced in
  `onepassworditem-volsync-restic.yaml`. The item must provide
  `RESTIC_REPOSITORY`, `RESTIC_PASSWORD`, `AWS_ACCESS_KEY_ID` and
  `AWS_SECRET_ACCESS_KEY`. Keep the restic password outside this cluster as
  well: without it the repository cannot be read.
- `networkpolicy-volsync-mover-egress.yaml` lets only the VolSync mover Pods
  (label `app.kubernetes.io/created-by: volsync`) resolve DNS and reach public
  IPv4 addresses on TCP/443, because the namespace is default-deny.
- The broker-created `google-oauth-broker-state` Secret is owned by the broker
  Deployment and is outside this backup. If it is lost while the broker is
  running, it remains absent until the broker restarts. Restarting creates an
  empty Secret, and Google authorization must be completed again.

Check the backup:

```sh
kubectl -n hermes get replicationsource hermes-data
```

`LAST SYNC` is populated after the first successful run. To restore, create a
`ReplicationDestination` for a new PVC in the same pattern as
`apps/restore/volsync-restores.yaml` and mount it on a scratch Pod; do not
restore over the live `hermes-data` while the Hermes Pod is running.

## Bootstrap and acceptance

1. Manually synchronize the `hermes` Application and confirm that the PVC is
   Bound and the Pod is Healthy.
2. Confirm the process and capability boundary: s6 PID 1 may run as root, but
   Hermes services must run as UID/GID 10000. Do not weaken the security
   context if this check fails; collect evidence and reassess first.
3. Complete the Codex device OAuth flow from an authorized operator session.
   The resulting credentials must stay on `/opt/data`, never in Git or a
   Kubernetes Secret.
4. Restart the Pod and verify that OAuth state persists, only approved DNS and
   public HTTPS egress works, and a deliberately harmless Kanban card survives
   the restart. Confirm that the previous worker is reclaimed/requeued by the
   embedded dispatcher, then completes exactly once after its retry; do not
   create a second dispatcher or a second Pod to test this.
5. Confirm the first `hermes-data` VolSync backup completes (see
   [PVC backup](#pvc-backup)) and prove an isolated restore before enabling
   automated sync/prune/self-heal.
6. Before the migration sync, record or back up the unmasked PVC copies of
   `config.yaml` and `SOUL.md` if they exist. After sync, verify that both are
   writable regular files owned by UID/GID 10000, then make and restart-test a
   harmless runtime configuration change.
7. Verify the GitHub broker without printing the token: check that
   `/var/run/github-token/expires_at` exists in the Hermes container and run
   `gh api rate_limit`. Clone/fetch an allowed repository over HTTPS, create a
   test work branch, stage a harmless regular-file change, run
   `github-commit-staged`, and confirm the resulting commit is Verified before
   opening a test pull request.

The Managed Scope defaults the interactive parent to Claude Sonnet 5.5 /
Anthropic at Medium effort. The top-level fallback chain lets the conversation
fall back to GPT-6.1 Terra. An OpenAI-routed Kanban card can fall back to
Sonnet or Terra when eligible; card model overrides specify the primary route,
not a Sol-only execution guarantee. Select
`gpt-6-luna` / `openai-codex` for bounded execution cards and
`gpt-6.2-sol` / `openai-codex` for unresolved decisions. A card without an
explicit model override uses the Sonnet profile default; it is not implicitly a
Luna worker. Delegated children default to GPT-6 Luna / XHigh / Priority
Processing and have an explicit Sonnet fallback. The `compression`,
`title_generation`, `approval`, and `goal_judge` auxiliary tasks use GPT-6 Luna
with Claude Haiku 5.5 as their fallback. Cron remains pinned to GPT-6 Luna /
OpenAI-Codex as its primary model. Jobs without their own route pin inherit the
top-level fallback chain; individually pinned jobs do not. Astra 6.3 is used
only through an explicit Sol-authored escalation card; never as an automatic
route or fallback. Do not automatically select or fall back to Fable.

Generated ConfigMaps carry a content-hash name suffix, and kustomize rewrites
every reference to it. Editing `apps/hermes/config.yaml` therefore renames the
`hermes-config` ConfigMap, which changes the Pod template so an Argo
CD synchronization recreates the Pod and rereads Managed Scope; no checksum
annotation is maintained by hand. Because the
Deployment uses `Recreate`, synchronization interrupts any in-flight Kanban
worker; synchronize only when no card is running. After sync, exercise one
non-destructive delegated task and confirm that the provider accepts Priority
Processing without exposing credentials.

Unpinned cron jobs retain a provider/model snapshot and fail closed after a
global model change. After rollout, re-save each affected job's inference axes
or explicitly pin it to `gpt-6-luna` / `openai-codex`, then verify its next
execution. Inspect every nonterminal Kanban card before dispatch and replace
stale `model_override` values; a missing override inherits the Sonnet profile
default and must not be treated as a Luna worker.

## Rollback

Revert the Deployment or set its replica count to zero through Git; preserve
the PVC. Do not delete the Application with cascading deletion and do not
delete `hermes-data` until backup and data-retention consequences have been
reviewed.
