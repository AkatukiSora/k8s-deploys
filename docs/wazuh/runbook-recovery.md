# Wazuh バックアップ・復旧・ロールバック

設計は [README](README.md)。未実行の手順書であり、導入後の最初の復旧演習で実測値（所要時間・容量）に更新する。

## 保全する対象

| 対象 | 場所 | 失うと |
| --- | --- | --- |
| indexer データ | `/var/lib/wazuh-indexer` | 検出履歴の喪失 |
| manager 状態 | `/var/wazuh-manager`（脆弱性フィードは再取得可）、`/etc/wazuh-manager`（`client.keys`、CA、グループ） | agent の再登録が必要 |
| 証明書・資格情報 | `wazuh-install-files.tar`、`/etc/wazuh-*/certs` | 再構築時に agent の信頼関係が崩れる |
| 設定 | `/etc/wazuh-*`、`/etc/rsyslog.d`、`/etc/nftables.conf` | 手順書から再作成可（雛形は repo） |
| 生ログ | `/srv/wazuh-archive` | 調査材料の喪失（30 日分） |

## バックアップ（3 層）

| 層 | 手段 | 頻度 | 独立性 |
| --- | --- | --- | --- |
| 1. VM | Proxmox vzdump → `cephfs` | 週 1 | 同じ Ceph。VM 誤操作のみ防ぐ |
| 2. indexer | indexer snapshot（fs リポジトリ → `/srv/wazuh-archive/snapshots`） | 日 1 | VM 内。2 へ送る前提 |
| 3. オフサイト | restic（暗号化）で `snapshots`、`/etc/wazuh-*`、`wazuh-install-files.tar`、`/var/wazuh-manager/etc` 相当を外部へ | 日 1 | Ceph・クラスタから独立 |

- 3 の保存先は未決定（候補: Cloudflare R2 の専用 bucket + 専用 token）。token と restic パスワードは 1Password 管理で、VM 上にはバックアップ専用の最小権限のものだけを置く。
- 現状 Proxmox の vzdump ジョブは 0 件。層 1 のジョブは導入時に別途追加する（この PR では作成しない）。
- snapshot リポジトリの登録 API と restore 手順は、導入した 5.0.0 の indexer（OpenSearch ベース）で実機確認してから確定する。**未検証**。

## 復旧シナリオ

### A. サービス単体の障害

```bash
sudo systemctl status wazuh-indexer wazuh-manager wazuh-dashboard
sudo journalctl -u wazuh-indexer -n 100 --no-pager
```

ディスク逼迫・heap 不足が多い。まず `df -h` と indexer ヒープを確認する。

### B. VM 喪失（ディスク破損・誤削除）

1. `protection = true` により通常の destroy は拒否される。意図した削除以外では Proxmox のバックアップから復元する。
2. 層 1 の vzdump から復元。なければ手順 C。
3. 復元後、`/etc/wazuh-manager/client.keys` と証明書が一致していれば agent は自動で再接続する。

### C. 新規再構築（Ceph 全損・復元不可）

1. `terraform apply` で VM を再作成し、[導入手順](runbook-install.md) §2–§3 を実行する。
2. オフサイトから `/etc/wazuh-manager`（CA と `client.keys`）と証明書を復元する。**復元しない場合は全 agent の再登録が必要**。
3. indexer snapshot を復元し、検出履歴を戻す。
4. agent の `status` が `active` に戻ることを確認する。

復旧演習: 導入後 2 週間以内に C を別 VM で 1 回実施し、所要時間を記録する。

## ロールバック

| 段階 | 戻し方 | データへの影響 |
| --- | --- | --- |
| VM 作成前 | PR を close | なし |
| VM 作成後〜Wazuh 導入前 | `terraform state` で `protection = false` に変更する reviewed change の後 `terraform destroy` | VM 削除のみ |
| Wazuh 導入後 | VM の停止（`qm shutdown`）。agent は送信先不達でバッファし、manager 復旧後に再接続 | 停止中のイベントは agent の保持量を超えると欠落 |
| agent 撤去 | Fedora: `sudo rpm -e wazuh-agent`、Windows: MSI のアンインストール | 該当端末のみ |
| 外部連携（Talos 等） | 追加した patch を取り除く。draft のまま適用していなければ作業不要 | なし |
| authentik | 追加 PR を revert。SSO を無効化しても basic 認証で入れる | なし |

5.0.0 から 4.14.12 への後退: in-place 不可。新規 VM に 4.14.12 を構築し、agent を再登録する（データは持ち越さない前提、README §2）。
