# Authentik SSO Applications

## Scope

このドキュメントは Authentik Forward Auth / Proxy Provider ではなく、アプリ側で native OIDC / OAuth / RBAC を扱う構成のみを対象にします。

対象:

- Argo CD
- Coder
- Immich
- Grafana
- Nextcloud
- Vikunja
- GitLab
- Personal OS
- Hermes Webapp

除外:

- CryptPad
- Uptime Kuma
- InfluxDB
- Caddy test
- Policy Reporter UI
- Proxmox

## Group naming

人間に付与する group と、アプリ権限を表す group を分離します。

- `team:*`: 人間管理用 group
- `app:*`: 権限そのものを表す group

アプリ側 RBAC / OIDC 判定は `app:*` だけを参照します。

```text
team:<team-name>
app:<service>:<scope-type>:<scope-name>:<role>
app:<service>:global:<role>
```

`team:* -> app:*` の親子関係は Authentik Blueprint で管理します。
`team:owner` は Personal OS の `app:personal-os:user` も継承します。
個人へ `app:*` group を直接割り当てず、既存の team assignment を使います。

Legacy group:

- `kubernetes-users`
- `proxmox-users`

これらの direct-access 用 legacy group は IaC ではもう管理しません。

Authentik 上の group membership は広く持たせてもよく、OIDC の `groups` claim 側で application ごとに絞り込みます。

アプリ向け provider の `groups` claim は direct membership ではなく `request.user.all_groups()` ベースの effective membership を返すため、nested `app:*` group も downstream に見えます。

OIDC group claims は application ごとに prefix で必ず絞り込みます。

- `app:authentik:*` は Authentik 以外に出しません
- `app:k8s:*` は Kubernetes 以外に出しません
- `app:proxmox:*` は Proxmox 以外に出しません
- `app:argocd:*` / `app:coder:*` / `app:immich:*` / `app:grafana:*` / `app:nextcloud:*` / `app:gitlab:*` は各 application だけに出します
- `app:vikunja:*` は Vikunja 以外に出しません
- `app:personal-os:*` は Personal OS 以外に出しません
- `app:hermes:*` は Hermes Webapp 以外に出しません
- `app:cloudflare:*` は Cloudflare Access 以外に出しません
- `app:*` を全 provider に一律配信しません

Proxmox は例外で、Authentik 内部の `app:proxmox:*` から Proxmox-safe な `proxmox-*` claim へ変換します。

## Group to role mapping

| Application | Groups                                   | Role / intent                   |
| ----------- | ---------------------------------------- | ------------------------------- |
| Authentik   | `app:authentik:global:admin`             | Authentik admin candidate       |
| Kubernetes  | `app:k8s:cluster:viewer`                 | custom cluster-wide read-only role |
| Kubernetes  | `app:k8s:cluster:operator`               | namespace-bound operator role   |
| Kubernetes  | `app:k8s:cluster:admin`                  | cluster-admin candidate         |
| Proxmox     | `app:proxmox:cluster:main:admin`         | Proxmox admin candidate         |
| Proxmox     | `app:proxmox:cluster:main:auditor`       | Proxmox read-only candidate     |
| Argo CD     | `app:argocd:global:admin`                | `role:admin`                    |
| Argo CD     | `app:argocd:global:sync`                 | `role:deployer`                 |
| Argo CD     | `app:argocd:global:readonly`             | `role:readonly`                 |
| Coder       | `app:coder:global:admin`                 | Admin                           |
| Coder       | `app:coder:global:user`                  | User / Member                   |
| Coder       | `app:coder:global:auditor`               | Auditor                         |
| Coder       | `app:coder:global:template-admin`        | Template Admin                  |
| Immich      | `app:immich:global:admin`                | Immich admin candidate          |
| Immich      | `app:immich:global:user`                 | normal user                     |
| Grafana     | `app:grafana:global:admin`               | Admin                           |
| Grafana     | `app:grafana:global:editor`              | Editor                          |
| Grafana     | `app:grafana:global:viewer`              | Viewer                          |
| Nextcloud   | `app:nextcloud:global:admin`             | Nextcloud admin candidate       |
| Nextcloud   | `app:nextcloud:global:user`              | normal user                     |
| Nextcloud   | `app:nextcloud:global:group-admin`       | Nextcloud group admin candidate |
| Vikunja     | `app:vikunja:team:personal:member`       | Access and sync to `Personal`   |
| Vikunja     | `app:vikunja:team:nkc-ug:member`         | Access and sync to `NKC-UG`     |
| GitLab      | `app:gitlab:global:admin`                | `admin_groups`                  |
| GitLab      | `app:gitlab:global:user`                 | `required_groups`               |
| GitLab      | `app:gitlab:global:observer`             | Reporter / auditor-equivalent   |
| GitLab      | `app:gitlab:global:external-user`        | `external_groups`               |
| Cloudflare  | `app:cloudflare:resource:argocd:access`  | Access to Argo CD at the edge   |
| Cloudflare  | `app:cloudflare:resource:proxmox:access` | Access to Proxmox at the edge   |
| Cloudflare  | `app:cloudflare:resource:hermes:access`  | Access to Hermes Webapp at the edge |
| Hermes      | `app:hermes:user`                        | Sign in to the Hermes Webapp    |
| Cloudflare  | `app:cloudflare:resource:kubernetes:access` | Access to private Kubernetes API at the edge |
| Cloudflare  | `app:cloudflare:profile:external-kubernetes` | Selects the external-only WARP profile through SCIM |

## Callback URLs

| Application   | Callback URL                                                         |
| ------------- | -------------------------------------------------------------------- |
| Argo CD       | `https://argocd.akatuki-host.com/auth/callback`                      |
| Coder         | `https://coder.akatuki-host.com/api/v2/users/oidc/callback`          |
| Immich        | `https://photos.akatuki-host.com/auth/login`                         |
| Immich        | `https://photos.akatuki-host.com/user-settings`                      |
| Immich mobile | `app.immich:///oauth-callback`                                       |
| Immich mobile | `https://photos.akatuki-host.com/api/oauth/mobile-redirect`          |
| Grafana       | `https://grafana.akatuki-host.com/login/generic_oauth`               |
| Nextcloud     | `https://nextcloud.akatuki-host.com/apps/user_oidc/code`             |
| Vikunja       | `https://vikunja.akatuki-host.com/auth/openid/authentik`             |
| GitLab        | `https://gitlab.akatuki-host.com/users/auth/openid_connect/callback` |

## App notes

### Argo CD

- Uses native `oidc.config` in `argocd-cm`
- Uses native Casbin RBAC in `argocd-rbac-cm`
- `policy.default` is set to `role:authenticated` with no useful permissions
- `app:argocd:global:sync` can view, sync, and read logs only
- OIDC `groups` claim is scoped to `app:argocd:*`

### Coder

- Native OIDC is configured declaratively by env vars
- Password auth remains enabled until OIDC login is verified
- Group to Coder role sync is not fully declared in this repo
- Initial role assignment after first login is a manual or API-backed operational step
- OIDC `groups` claim is scoped to `app:coder:*`

Suggested manual flow:

1. Login once via Authentik
2. Promote `app:coder:global:admin` users to Admin
3. Assign Auditor / Template Admin roles if your Coder edition and API flow support them cleanly
4. Only then consider `CODER_DISABLE_PASSWORD_AUTH=true`

### Immich

- Authentik provider/application is managed declaratively
- Immich app-side OIDC settings are not managed from this repo today
- Configure OAuth in Immich admin settings manually
- Login starts with an explicit Authentik authorization prompt so the destination service is visible to the user
- OIDC `groups` claim is scoped to `app:immich:*`

Required Immich admin settings:

1. Enable OAuth login
2. Issuer URL: `https://auth.akatuki-host.com/application/o/immich/`
3. Client ID: `immich`
4. Client secret from `immich-oidc-client-secret`
5. Scope: `openid email profile`
6. Mobile redirect support enabled

Limitation:

- `app:immich:global:admin` is an Authentik access-control group
- Immich admin promotion may still require a manual in-app action after first login

### Grafana

- Generic OAuth is configured declaratively in Helm values
- Users outside the mapped groups receive `None` and are denied when `role_attribute_strict=true`
- First implementation uses Grafana org `Admin`, not `GrafanaAdmin`
- OIDC `groups` claim is scoped to `app:grafana:*`

### Nextcloud

- This repo now treats Nextcloud as a fresh k8s deployment
- `user_oidc` bootstrap is attempted from chart hook scripts using `occ`
- A break-glass local admin remains via `nextcloud-admin`
- OIDC `groups` claim is scoped to `app:nextcloud:*`

Break-glass path:

- If OIDC is the only visible login method, append `?direct=1` to the login URL and use the local admin from `nextcloud-admin`

Operational caveat:

- `occ app:install user_oidc` pulls from the Nextcloud app store at runtime
- If cluster egress blocks that, build or supply an image with `user_oidc` preinstalled

Current limitation:

- Group provisioning is enabled for whitelisted `app:nextcloud:*` groups
- Mapping a provisioned Nextcloud group to platform admin / group-admin rights still needs manual verification and may remain a manual admin task

### Vikunja

- Native OIDC is configured declaratively in Helm values
- Local authentication is disabled, so Authentik is the only login source
- `service.enableregistration=false` blocks local self-registration, but OIDC first login still creates the Vikunja user record
- OIDC `groups` claim is scoped to `app:vikunja:*`
- OIDC `vikunja_groups` claim is generated from a data-driven mapping in the Authentik blueprint so future team additions only require extending one mapping table

Initial Authentik to Vikunja team mapping:

- `app:vikunja:team:personal:member` -> `Personal`
- `app:vikunja:team:nkc-ug:member` -> `NKC-UG`

Operational model:

- Authentik `app:vikunja:team:*` groups both gate who may log in and drive Vikunja team creation and membership sync through `vikunja_groups`
- `team:owner` does not implicitly inherit Vikunja team membership because `Personal` must remain explicit and private
- Projects should be shared to Vikunja teams, not to individual users

Current limitation:

- This repo does not attempt to automate Vikunja team-admin flags or per-project rights via API
- Team membership is declarative through OIDC, while project sharing remains a Vikunja-side operation

### GitLab

- Only Authentik provider/application and external GitLab docs are managed here
- GitLab itself is not deployed by this repository
- No separate Kubernetes `OnePasswordItem` is required for GitLab because it is external
- Use `GITLAB_OIDC_CLIENT_SECRET` from `authentik-blueprints-oidc` as the canonical stored secret
- OIDC `groups` claim is scoped to `app:gitlab:*`

### Personal OS

- Application slug is `personal-os`; client ID is `personal-os-web`.
- Issuer is `https://auth.akatuki-host.com/application/o/personal-os/`.
- The app requests only the `openid` scope.
- Redirect URI is `https://personal-os.sora-lab.dev/auth/callback`.
- The Application binding uses `app:personal-os:user`, inherited by the existing
  `team:owner` group. This adds login access to the new application for current
  `team:owner` members without changing other applications' permissions.
- The application also checks the exact issuer and subject against its
  configured owner subject. Group membership does not replace that check.

To register the owner subject, an administrator selects their own user in the
provider's user preview after the Blueprint is applied, verifies the resulting
`iss` and `sub`, and stores only `sub` in the `owner_subject` field of the
dedicated Personal OS secret item. Do not substitute a numeric user ID,
username, or email. After deployment, verify that the real login returns the
same issuer and subject. Do not copy JWTs, authorization codes, or cookies into
logs or messages.

### Hermes Webapp

- Application slug is `hermes`; client ID is `hermes-webapp`.
- The client is a public PKCE client with no secret, so no Secret item exists.
- Issuer is `https://auth.akatuki-host.com/application/o/hermes/`.
- Redirect URI is `https://hermes.sora-lab.dev/auth/callback`.
- The Application binding uses `app:hermes:user`, inherited by `team:owner`.
- Hermes has one owner: everyone who signs in acts as that owner and shares
  chats, memory, tools and the credential vault. Keep `app:hermes:user` limited
  to the owner.
- Cloudflare Access admits requests at the edge through
  `app:cloudflare:resource:hermes:access`, also inherited by `team:owner`. The
  existing `Cloudflare Access profile claims` mapping already exposes every
  `app:cloudflare:*` group, so no mapping change is needed.

### Cloudflare Access

- Cloudflare Access is treated as an edge access layer, not as the source of app-internal RBAC
- OIDC `groups` claim is scoped to `app:cloudflare:*` only
- Argo CD and Proxmox continue to use their own downstream RBAC after Cloudflare admission
- Use `CLOUDFLARE_OIDC_CLIENT_SECRET` from `authentik-blueprints-oidc` as the canonical stored secret
- Current edge access groups include `app:cloudflare:resource:argocd:access`, `app:cloudflare:resource:proxmox:access`, and `app:cloudflare:resource:kubernetes:access`
- `team:k8s-external-viewer` and `team:k8s-external-operator` each inherit the baseline `team:k8s-external` network grant and exactly one Kubernetes authorization role
- Cloudflare Device Profile and Gateway group selectors require SCIM to synchronize `app:cloudflare:profile:external-kubernetes`; Access login itself continues to evaluate the OIDC `groups` claim
- Existing Argo CD / Proxmox people-facing assignment stays on the current `team:*` groups that already inherit those app permissions
- In the current IaC, `team:owner` inherits both Cloudflare Access groups so the existing owner path remains functional

Example Omnibus config:

```ruby
gitlab_rails['omniauth_enabled'] = true
gitlab_rails['omniauth_allow_single_sign_on'] = ['openid_connect']
gitlab_rails['omniauth_block_auto_created_users'] = false

gitlab_rails['omniauth_providers'] = [
  {
    name: 'openid_connect',
    label: 'Authentik',
    args: {
      name: 'openid_connect',
      scope: ['openid', 'profile', 'email'],
      response_type: 'code',
      issuer: 'https://auth.akatuki-host.com/application/o/gitlab/',
      discovery: true,
      client_auth_method: 'query',
      uid_field: 'sub',
      client_options: {
        identifier: 'gitlab',
        secret: '<client-secret>',
        redirect_uri: 'https://gitlab.akatuki-host.com/users/auth/openid_connect/callback',
        gitlab: {
          groups_attribute: 'groups',
          required_groups: [
            'app:gitlab:global:user',
            'app:gitlab:global:admin',
            'app:gitlab:global:observer'
          ],
          admin_groups: ['app:gitlab:global:admin'],
          external_groups: ['app:gitlab:global:external-user']
        }
      }
    }
  }
]
```

GitLab caveat:

- Web SSO does not replace SSH keys
- Web SSO does not replace Personal Access Tokens
- Web SSO does not replace deploy tokens
- Web SSO does not replace runner tokens

## Break-glass guidance

| Application | Break-glass path                                                              |
| ----------- | ----------------------------------------------------------------------------- |
| Argo CD     | keep local `admin` until OIDC and RBAC are verified                           |
| Coder       | keep password auth enabled until OIDC is verified                             |
| Grafana     | keep existing local admin secret and do not disable login form until verified |
| Nextcloud   | preserve `nextcloud-admin`; use `?direct=1` if OIDC is the default            |
| Immich      | keep existing admin account usable until OIDC is verified                     |
| GitLab      | handled externally on GitLab side                                             |

## Verification checklist

### Authentik

1. Blueprint imports cleanly
2. All required `team:*` and `app:*` groups exist
3. Providers exist for Argo CD, Coder, Immich, Grafana, Nextcloud,
   GitLab, Personal OS, and Hermes Webapp
4. Applications are visible in the Authentik catalog
5. Access bindings are restricted to the intended groups
6. `iss` matches the provider slug URL
7. `aud` matches the client ID
8. If present, a provider's `groups` mapping exposes only its own
   `app:<service>:*` groups

### Cloudflare Access

1. Authentik login works from Cloudflare Zero Trust
2. `groups` includes only `app:cloudflare:*`
3. `app:cloudflare:resource:argocd:access` can pass the Argo CD edge policy
4. `app:cloudflare:resource:proxmox:access` can pass the Proxmox edge policy
5. Users without the Cloudflare edge access groups are denied before reaching the upstream app

### Argo CD

1. Authentik login works
2. `app:argocd:global:admin` receives admin access
3. `app:argocd:global:readonly` receives readonly access
4. `app:argocd:global:sync` can sync but cannot delete apps, edit repos, edit clusters, or exec into workloads

### Coder

1. Authentik login works
2. Password auth remains enabled during rollout
3. Newly created OIDC users can be mapped to the intended internal roles operationally

### Immich

1. Web login works
2. Mobile login works
3. Existing identities are not duplicated unexpectedly
4. Admin promotion flow is documented and tested

### Grafana

1. Authentik login works
2. `app:grafana:global:admin` -> Admin
3. `app:grafana:global:editor` -> Editor
4. `app:grafana:global:viewer` -> Viewer
5. Unmapped users are denied

### Nextcloud

1. Fresh install succeeds
2. `user_oidc` is installed and enabled
3. Provider bootstrap succeeds
4. OIDC login works
5. Break-glass local admin remains usable

### GitLab

1. Authentik provider exists
2. External GitLab config has been updated
3. `required_groups` / `admin_groups` / `external_groups` are set as intended
