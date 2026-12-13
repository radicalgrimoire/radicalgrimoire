# Lore Server 構築・更新スクリプト

Ubuntu の同一 host に、構築済みの lore-auth-bridge と接続する Lore Server を配置する。
[構築手順](../../lore/setup/lore-server/README.md)と
[更新手順](../../lore/operations/004-upgrade.md)の補助であり、bridge、nginx、Entra ID、
証明書の構築や、service の起動・停止・有効化は行わない。

> **注意:** 新規構築は実機記録に基づく社内 IP / plaintext 構成で、Lore gRPC の認証
> token を含む通信は暗号化されない。firewall 等で必要な社内 network に制限する。
> スクリプトは firewall を設定しない。DNS / TLS 構成は対象外。
> 一般化した手順とこのスクリプトの Ubuntu 実機での通し検証は未実施。

## 共通の準備

- Lore・bridge・CLI の revision、wire / store 互換性と migration の有無を確認する。
- bridge 側の構築、certificate、service user と directory を先に用意する。新規構築時は
  bridge と nginx を起動し、[bridge の受入確認](../../lore/setup/lore-auth-bridge/009-acceptance.md)
  を済ませる。
- 永続 storage の mount と device を `findmnt --mountpoint /datadrive` で確認する。
  スクリプトは mount point の有無を確認するが、device の正しさは判断しない。
- source checkout の revision を固定し、Rust と Cargo を管理 user に用意する。
  スクリプトは依存 package のインストール、clone や checkout を行わない。

## Build

checkout は指定 revision で clean な状態にする。以下の command はこの repository の
root directory から実行する。管理 user で次を実行する。

```bash
bash scripts/lore-server/lore-server.sh build \
  --source-dir "$HOME/src/lore" --revision <LORE_REVISION>
```

`cargo build --locked --release` で CLI と server を build し、commit hash と SHA-256 を表示する。
build 先は `<source-dir>/target/release`。revision、出力と互換性確認の結果を運用記録に残す。
checkout に未コミットの変更や未追跡 file がある場合、または revision が異なる場合は中止する。

## 新規構築

管理者が bridge 設定の issuer、audience、host と server 設定の整合性を確認し、
実際の IPv4 address に置き換えて実行する。

```bash
sudo bash scripts/lore-server/lore-server.sh install \
  --build-dir "$HOME/src/lore/target/release" --server-host <SERVER_IP>
```

既定の配置先は `/opt/lore/bin`、`/opt/lore/config/lore-server/production.toml`、
`/datadrive/lore/store`、`/etc/systemd/system/loreserver.service`。既存の certificate
`/opt/lore/certs/lore-server.crt` と `.key` を使い、生成・更新しない。
既存の binary、設定、unit、store は上書きしない。途中で失敗した場合、作成済み file や
directory は自動で削除されない。内容を確認してから対処する。

サービスの起動は行わない。[systemd と起動](../../lore/setup/lore-server/004-systemd.md)に
従い権限を確認し、`systemctl daemon-reload` と起動を管理者が行う。その後
[受入確認](../../lore/setup/lore-server/005-acceptance.md)で認証と repository 操作まで確認する。

## 更新

[バックアップと復旧](../../lore/operations/002-backup-recovery.md)に従い writer をすべて
停止し、Lore Server と bridge を停止したまま、同一時点の recovery set を作成する。
内容と復元方法、容量、互換性、rollback 条件を管理者が確認してから実行する。

```bash
sudo bash scripts/lore-server/lore-server.sh update \
  --build-dir "$HOME/src/lore/target/release" \
  --backup-dir /backup/lore/<RECOVERY_SET>
```

両 service が inactive であること、recovery set に手順で定めた directory と systemd /
nginx 設定があること、保存済み Lore binary が現在の binary と一致することを確認する。
これは **backup の完全性や同一時点の整合性の検証ではない**。更新するのは `lore` と
`loreserver` の binary のみで、設定、unit、certificate、DB、store は変更しない。
途中で失敗した場合、binary の一方だけが更新された可能性がある。service は停止したまま
調査し、必要なら recovery set に基づき復旧する。

手動で bridge を先に起動し、health / JWKS を確認してから Lore Server を起動する。
[更新後の受入](../../lore/operations/004-upgrade.md#4-起動と受入)と rollback の手順に従う。

## 配置先の変更

`--prefix`、`--mount-point`、`--data-root`、`--unit-dir`、`--user`、`--group` は install /
update のどちらでも指定できる。path は絶対 path とし、空白や systemd の特殊文字を含めない。
`--data-root` は mount point の配下にする。install で生成する設定、unit と certificate
参照も指定値に従う。既存環境の update では実際の配置先を指定し、設定は別途確認する。
詳細は `bash scripts/lore-server/lore-server.sh --help` を参照。

隔離した一時 directory と command stub を用いたスクリプトのテスト:

```bash
python3 scripts/lore-server/test_lore_server.py
```
