# Proxmox 上に空の Talos VM を用意する

対象は **Proxmox VE、管理ネットワーク、Ceph が稼働済みで、対象の VM とディスクを失った場合**。
2026-12-31 の PVE 9.2.21 の構成を [vms.yaml](vms.yaml) に記録した。
物理ホストの構築、既存 VM の更新、既存 RBD の接続、ISO の起動、HA 登録は行わない。
VM の新規作成はディスクを割り当てる。日常の構成同期には使わない。

| Talos | 配置 / VMID | vCPU / RAM / OS disk | CPU | net0 → net1 → net2 |
| --- | --- | --- | --- | --- |
| c1–c3 | node1 / 2501–2503 | 4 / 10 GiB / 64 GiB | x86-64-v2-AES | k8s → exSrv → ceph |
| w1–w3 | node1 / 2531–2533 | 8 / 16 GiB / 96 GiB | x86-64-v2-AES | k8s → ceph → lb10 |
| w4 | node2 / 2534 | 4 / 6 GiB / 32 GiB | x86-64-v3 | k8s → ceph → lb10 |

NIC は VirtIO。ceph と lb10 は MTU 9000。c3 の exSrv だけ既存設定で firewall フラグがない。
w1–w3 の writeback は現在の構成に合わせた。再作成先でキャッシュ方針と電源喪失時の保護を確認する。
VM 名、SDN、ストレージ ID が変わったら作業前に構成を見直す。実行は 1 台ずつ行う。

## 1. オフラインで確認

管理端末で ansible-core 2.21.4 を用意する。既定の `plan` は接続を行わず引数だけを表示する。
例では c1 を選んでいる。VMID とディスク構成を照合する。表示した引数の直接実行は事前確認を通らない。

```bash
cd recovery/proxmox
ansible-playbook -i inventory.ini talos-vm.yaml -e talos_node=c1
```

## 2. 既存 VM と残存データの確認

管理端末から [inventory.ini](inventory.ini) の node1 に root で SSH できること、
ホスト鍵、PVE クラスタと Ceph の識別子、quorum、対象ノードを確認する。
node2 の操作も node1 上の pvesh から PVE クラスタ経由で行う。
ネットワークが別環境と衝突しないよう、管理経路以外を隔離する。既存データが残る場合は先に保全する。

```bash
ansible-playbook -i inventory.ini talos-vm.yaml --check -e talos_node=c1 -e pve_mode=preflight
```

このモードでは読み取り専用の `pvesh get` だけを実行する。クラスタ全体で同じ VMID または名前、
あるいは ceph_rbd に同じ VMID のボリュームが 1 本でもあれば停止する。稼働中の環境でこの失敗は正常。
PVE から見えない残存ディスク、別ストレージ、別 VMID への移動は検知できない。
既存の暗号化済みディスクは、元の EFI と vTPM の状態を対応付けて別途復旧する。
新規 vTPM を接続しても失われた鍵は復元できない。

## 3. 全損時に明示的に新規作成

対象の全損を確認し、計画・VMID・空き容量・ネットワークに問題がない場合に限る。
次の例は **実際に c1 と新しい RBD 3 本を作成する**。作成前に事前確認を再実行する。

```bash
ansible-playbook -i inventory.ini talos-vm.yaml -e talos_node=c1 -e pve_mode=create -e confirm_new_vmid=2501
```

作成後は PVE のタスク、停止状態、VM 設定、SCSI / EFI / TPM のボリューム、NIC の順を確認する。
新規 MAC アドレスは PVE が割り当てる。DHCP、フィルタ、DNS と照合する。
自動起動は復旧中のため無効にした。途中で失敗した場合はタスクのログと残存物を確認し、
一括再実行やディスク削除をしない。誤作成時も停止したまま VMID と新規ボリュームを特定する。

[Talos の Proxmox ガイド](https://docs.siderolabs.com/talos/v1.14/platform-specific-installations/virtualized-platforms/proxmox)
に沿って OVMF の EFI 4m で事前登録鍵を無効にし、TPM 2.0 と Secure Boot 用 ISO を使う。
ISO を ide2 に接続し、信頼するメディアから起動する。鍵の登録と Secure Boot を確認し、
[Talos 構築手順](../../talos/README.md#クラスタ全損時の新規構築)に進む。
インストール後に ISO を取り外し、再起動と自動復号、配置とデータ復旧を確認してから
必要な VM の onboot と HA を復旧する。
