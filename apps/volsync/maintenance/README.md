# VolSync stale-lock cleanup

`installs/volsync-maintenance.yaml` deploys one CronJob and one CiliumNetworkPolicy in each of the six namespaces below. The jobs run only `restic unlock --no-cache`; they do not start a VolSync mover or run backup, forget, prune, or repository initialization.

| Namespace | CronJob | Existing repository Secret | UTC schedule |
|---|---|---|---|
| `hermes` | `volsync-unlock-hermes-data` | `volsync-restic-hermes-data` | `2,32 * * * *` |
| `immich` | `volsync-unlock-immich-library` | `volsync-restic-immich-library` | `4,34 * * * *` |
| `influxdb` | `volsync-unlock-influxdb2-data` | `volsync-restic-influxdb2` | `6,36 * * * *` |
| `monitoring` | `volsync-unlock-prometheus-db` | `volsync-restic-prometheus-db` | `8,38 * * * *` |
| `nextcloud` | `volsync-unlock-nextcloud-data` | `volsync-restic-nextcloud-data` | `10,40 * * * *` |
| `vikunja` | `volsync-unlock-vikunja-data` | `volsync-restic-vikunja-data` | `12,42 * * * *` |

## Safety boundary

`restic unlock` removes locks that restic itself classifies as stale; it does not prove that the process which created a lock has exited. Restic treats a lock as stale after more than 30 minutes without an update, or when a lock from the same OS hostname refers to a PID that no longer exists. Cleanup Jobs run in separate Pods from the VolSync movers, so a live process whose lock has stopped updating for more than 30 minutes can still have its lock removed. The 30-minute schedule does not provide an immediate-recovery guarantee, and `Forbid` prevents overlap only between Jobs from the same CronJob, not between cleanup and a VolSync mover.

Each Job uses the pre-existing repository Secret in its own namespace through `envFrom`. This Application does not create namespaces, Secrets, PVCs, ServiceAccounts, or RBAC. Those namespaces and Secrets must already exist before the Application is reconciled. The Pod runs as UID/GID 10000 with a read-only root filesystem, no service-account token, and only a size-limited `/tmp` write volume.

The dedicated Cilium policy selects only Pods labeled `app.kubernetes.io/name=volsync-maintenance` and `app.kubernetes.io/component=restic-unlock`. It permits cluster DNS queries for Backblaze B2 names and TCP/443 to `*.backblazeb2.com` or `*.*.backblazeb2.com`. It intentionally does not use the `app.kubernetes.io/created-by=volsync` label selected by the existing broad mover egress policies.

## Pause and rollback

To pause future cleanup runs, set `spec.suspend: true` on the CronJob in `base/cronjob.yaml` through Git. Let any already-running Job finish; do not force-delete it. Keep the monitoring and existing repository resources unchanged.
