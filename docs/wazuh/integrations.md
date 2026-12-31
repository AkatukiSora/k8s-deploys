# Wazuh ログ連携の受け口

Wazuh 5.0 の manager は syslog を直接受けない。全ネットワーク系ログは Wazuh VM 上の rsyslog が受け、
VM 上の Wazuh agent の logcollector が読む（公式 `syslog-input-4x-to-5x` 移行ガイドの方式 B）。

```
UDM-Pro ─514─┐
Talos ─5140──┼▶ rsyslog (/var/log/remote/...) ─▶ agent <localfile> ─▶ manager
authentik/Argo CD (phase 2)
```

設定雛形: [`rsyslog-udm.conf.example`](../../wazuh/server/rsyslog-udm.conf.example)

## 導入順序

| 順 | 連携 | 方法 | 注意 |
| --- | --- | --- | --- |
| 1 | VM 自身 | agent 登録 | manager は自分自身を監視しないため必須 |
| 2 | Proxmox node | agent（Debian 系 package） | 5.0 agent の対応 OS を導入前に確認 |
| 3 | Fedora / Windows | agent | [導入手順](runbook-install.md) §6 |
| 4 | UDM-Pro | syslog 514 → rsyslog → `<localfile>` | UDM 側の転送設定は実機で確認する |
| 5 | Talos | `machine.logging` + `KmsgLogConfig` → 5140 | [draft](../../wazuh/drafts/talos-log-forwarding.patch.yaml) を `talos/patches/` に移すのは別 PR |
| 6 | authentik / Argo CD | ログ転送（方式は別途設計） | 未設計 |
| 7 | Falco / Tetragon | JSON を `<localfile>` で取り込み | 選定後 |

## agent の `<localfile>` 例（Wazuh VM の agent）

```xml
<localfile>
  <log_format>syslog</log_format>
  <location>/var/log/remote/*.log</location>
</localfile>
<localfile>
  <log_format>json</log_format>
  <location>/var/log/remote/talos/*.log</location>
</localfile>
```

どの decoder / integration が UDM・Talos に適用されるかは 5.0.0 の実機で確認する（**未検証**）。
一致しないイベントは `wazuh-events-v5-unclassified` に入り、元の行は `event.original` に残る。

## 制約

- Talos の log 転送は暗号化・認証がない。送信元を nftables で Talos ノードに限定する。
- rsyslog の受信ファイルは `logrotate`（30 日・圧縮）で管理し、`/srv/wazuh-archive` に置く（シンボリックリンクまたは `/var/log/remote` のマウント）。
- Kubernetes audit log は node 上のファイルで、現在は VM から読めない。phase 3 で forwarder を設計する。
