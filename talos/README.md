# Talos MachineConfig

このディレクトリはTalos MachineConfigのSource of Truthであり、生成済みMachineConfigは保持しない。

- `patches/common.yaml`: 全ノード共通の DNS Patch（`ResolverConfig`）
- `patches/roles/controlplane.yaml`: Control Plane共通設定（installer image、OIDC、controller-manager・scheduler、etcd、Layer 2 VIP）
- `patches/roles/worker.yaml`: Worker共通の installer image と RoutingRuleConfig Patch
- `patches/nodes`: ノード固有の hostname、ネットワーク（`LinkConfig`）、インストールディスク Patch
- `secrets`: 1Passwordに保管する平文Secretの扱いを説明する。平文は保存しない

## ネットワーク経路

物理NICの`eth*`名には`ens*`のalternate nameが設定される場合があるため、runtimeで解決できることを確認せずに名前を変更しない。各ノードの`ens18`には明示的なデフォルト経路（metric 100）を設定し、DHCP経路（既定metric 1024）は有効なままにする。適用前に経路を確認し、まず一台へ展開してから順序立てて広げること。リポジトリの編集だけではruntimeの経路は変更されない。

Workerの`RoutingRuleConfig`はMetalLB VIP範囲を`ens20`（VLAN 10直結）と
`ens18`（旧BGP経路）の両方で`unreachable`にする。kube-proxy nftablesのDNATが
RPDB判定より先に行われる前提で、Pod宛に変換された有効な通信は遮断せず、未変換の
VIP宛通信がデフォルト経路へ戻るループを防ぐ。`ens19`、cni0、flannel.1、loopback、
Control Planeにはルールを追加しない。

`10.127.0.0/24`を両interfaceに適用し、優先度1000（ens20）と1001（ens18）を
既存RPDBと衝突しない値として使う。Poolの範囲を変更する場合は、このCIDRと検証も
同時に更新すること。適用はまず一台で
`try`相当の確認を行い、疎通とループ停止を確認してから一台ずつ順序立てて展開する。
問題時はRoutingRuleConfigをGitから戻して再生成・同期し、元のルーティングへ戻す。

## 設定の記述形式とバージョン契約

`scripts/generate.sh`は、全ノードを`talosctl gen config --talos-version v1.14`（バージョン契約）で生成する。
契約により、生成される MachineConfig の形式が Talos 1.14 のマルチドキュメント形式になる。
全ノードが Talos 1.14 で動いていることが前提である。

- Patch は専用のドキュメントで記述する。
  - 共通: `UnattendedInstallConfig`（installer image とインストール先）、`ResolverConfig`
  - Control Plane: `KubeAuthenticationConfig`、`KubeControllerManagerConfig`、`KubeSchedulerConfig`、`Layer2VIPConfig`
  - Worker: `RoutingRuleConfig`
  - ノード固有: `LinkConfig`、`DHCPv4Config`、`HostnameConfig`、`KubeNodeConfig`（w4 のノードラベル）
- 1.14 の契約では、従来の`machine.install`・`machine.network`・`cluster.apiServer`・`cluster.controllerManager`・
  `cluster.scheduler`を同じ Patch に書くと検証エラーになる。
- **従来の形式のまま残るもの:** `cluster.etcd.extraArgs`（Talos 1.14 に etcd 用のドキュメントがない）。

kube-apiserver の OIDC は、従来の`--oidc-*`フラグではなく`KubeAuthenticationConfig`の JWT 認証で設定する。
ユーザー名の接頭辞は、従来のフラグの既定値と同じ「発行者 URL + `#`」にしている。グループの接頭辞は`oidc:`である。

installer image は`patches/common.yaml`の`UnattendedInstallConfig`に1か所だけ書く。
ノードの Talos をアップグレードする際は、この image のタグを実際のバージョンに合わせて更新する。

## CNI

`patches/roles/controlplane.yaml`は`KubeFlannelCNIConfig`に`$patch: delete`を指定し、Talosによる
Flannelの管理を止める。CNIはCiliumが担う（`apps/cilium`）。kube-proxyはTalosが引き続き管理する。

この設定を適用してもTalosは既存のFlannelを削除しない。

`KubeFlannelCNIConfig`はTalos 1.14のドキュメントなので、control planeにのみ記述する。
workerはCNIの設定を持たない（Flannelの管理は`controlplane`が担う）。

## MongoDB worker

`w4` は Proxmox の `x86-64-v3` CPU type を前提とする MongoDB 専用 worker
である。Talos patch は `workload.sora-lab.dev/mongodb-avx2=true` Kubernetes
node label を設定する。MongoDB workloads はこの label を nodeSelector で
選択し、AVX を公開しない既存 worker へ再配置してはならない。

同じ node に`workload.sora-lab.dev/mongodb-avx2=true:PreferNoSchedule`の taint を付け、MongoDB 以外の
Pod が優先的にほかの node へ配置されるようにする。soft な指定なので、ほかの node に空きがなければ
MongoDB 以外の Pod も載る。MongoDB（`apps/mender/mongodb`）はこの taint への toleration と PriorityClass
`mongodb-dedicated`（既定より高い優先度）を持ち、`w4`が逼迫したときは優先度の低い Pod を押しのけて
配置される。

`KubeNodeConfig`の taint は kubelet の登録時に適用される。登録済みの node に反映されない場合は
`kubectl taint node w4 workload.sora-lab.dev/mongodb-avx2=true:PreferNoSchedule`で同じ値を設定する。

## gVisor

`patches/common.yaml`の installer image（Image Factory schematic）は`siderolabs/gvisor`拡張を含み、全ノードで gVisor が使える。`runsc` runtime は拡張が containerd に登録する（`/etc/cri/conf.d/10-gvisor.part`）ため、containerd の追加 Patch は不要である。

gVisor は非特権の user namespace を必要とするため、`patches/common.yaml`の`SysctlConfig`で全ノードに`user.max_user_namespaces: "11255"`を設定する。この値は Talos の既定（KSPP 推奨）より緩い。

Coder の workspace Pod は gVisor 上で動かし、配置先は`w1`〜`w3`に限る。この3台に`workload.sora-lab.dev/coder-workspace=true`の node label を付け、RuntimeClass `gvisor`（`apps/coder`）がこの label を持つノードだけに Pod を配置する。`w4`は MongoDB 専用のため対象外である。

適用は`SysctlConfig`と`KubeNodeConfig`の変更のみで、一台ずつ`talosctl apply-config`で展開する。適用後に次を確認する。

```bash
talosctl -n 10.0.40.51,10.0.40.52,10.0.40.53 read /proc/sys/user/max_user_namespaces
kubectl get nodes -l workload.sora-lab.dev/coder-workspace=true
```

## Proxmox QEMU Guest Agent

`patches/common.yaml`のImage Factory schematicは`siderolabs/qemu-guest-agent`拡張を含み、全ノードのinstaller imageへ設定される。

起動ISOも同一schematicを含むTalos v1.13.6のものを使用する。

```text
https://factory.talos.dev/image/ce4c980550dd2ab1b17bbf2b08801c7eb59418eafe8f279833297925d67c7515/v1.13.6/metal-amd64.iso
```

Proxmox VM設定でもQEMU Guest Agentを有効にする。VirtIO NIC・ディスクはTalosが自動検出するため、追加の`virtio_*`カーネルモジュール指定は不要である。

## ディスク暗号化

`patches/common.yaml`の`VolumeConfig`は、`STATE`と`EPHEMERAL`をLUKS2で暗号化する。鍵はノードのTPMにシールし（`tpm: {}`、PCR 7）、`EPHEMERAL`は`lockToState`で`STATE`に束縛する。AES-NI（`x86-64-v2-AES`以上）のCPUではdm-cryptのCPU負荷は小さい。

この構成が防ぐのは、ディスクイメージ単体の持ち出し・流出である。vTPMの状態（`tpmstate0`）はディスクと同じCeph RBDに置かれるため、Cephの管理者権限を持つ攻撃者には効かない。外部鍵サーバ（KMS）は運用対象が増えるため採用していない。

TPM鍵を失った場合（vTPM状態の喪失など）は復号できない。データは復旧せず、ノードをSecretごと作り直す。

既存ボリュームは暗号化されない。空のパーティションだけが暗号化されるため、ノードを1台ずつ次の手順で移行する。

前提:

- Secure Bootが有効で、`talosctl -n <ip> get securitystate`が`secureBoot: true`であること。無効のままではPCR 7へのシールは意味を持たない。
- etcdスナップショットを取得済みで、`secret.yaml`が1Passwordに保管されていること。
- 移行前に、etcdのfsync時間の基準値を記録すること。移行後に大きく悪化していないことを確認する。

Worker（`w4`から順に）:

```bash
mise run talos-generate -- <node>
talosctl -n <ip> reset --system-labels-to-wipe STATE --system-labels-to-wipe EPHEMERAL --reboot
# メンテナンスモードに入ったら
talosctl apply-config --insecure -n <ip> -f talos/generated/<node>.yaml
kubectl get nodes -w
```

`reset`は既定（`--graceful=true`）でノードのcordon・drainとetcdメンバーの離脱を行うため、事前の`kubectl drain`は不要である。ノードがReadyに戻ったあと、cordonが残っていれば`kubectl uncordon <node>`を実行する。

Control Plane（`c3`、`c2`、`c1`の順）は、Workerと同じ手順を1台ずつ実行する。`reset`はetcdメンバーを自動で離脱させる。1台ごとに`talosctl -n <ip> etcd status`で3メンバーがそろい、`kubectl get nodes`で全ノードがReadyになってから次に進む。常に3台中2台以上のquorumを保つ。

確認:

```bash
talosctl -n <ip> get discoveredvolumes | grep -E 'sda[34]'
```

`STATE`（`sda3`）と`EPHEMERAL`（`sda4`）のパーティションが`luks`であること。`get volumestatus`の既定の表には暗号化の列がないため、`EPHEMERAL`の詳細（`-o yaml`の`encryptionProvider: luks2`）で補足確認してもよい。移行後は`talosctl -n <ip> reboot --mode powercycle`で再起動し、手動操作なしにReadyへ戻ること（TPMによる自動復号）も確認する。

## Render

1Passwordからダウンロードした同一クラスタの`secrets.yaml`をGit除外済みの`talos/secrets/secret.yaml`またはリポジトリ外へ置く。従来の`talos/secrets/secrets.yaml`もGit除外されるが、新規の配置には使用しない。

生成済みMachineConfigはGitへ保存しない。

特定ノードの適用用 MachineConfig は以下で生成する。出力先は Git ignore 済みの
`talos/generated/<node>.yaml` であり、既存クラスタの `secret.yaml` を使用する。

```bash
mise run talos-generate -- w4
```

既定以外の Secret または出力先を使う場合:

```bash
TALOS_SECRETS_FILE=/secure/path/secrets.yaml \
TALOS_OUTPUT_DIR=/secure/output \
mise run talos-generate -- w4
```
