# lore-auth-bridge の新規構築

host-native の Ansible と、別の選択肢である Dockerfile を用意する。どちらも
[社内 IP / plaintext 構成](../../lore/setup/lore-auth-bridge/README.md)向けの新規構築用。
既存環境の更新には使用せず、[更新手順](../../lore/operations/007-bridge-upgrade.md)に従う。
実機での通し検証は未実施。

> Lore gRPC の認証 token を含む通信は平文。firewall 等で信頼できる社内 network のみに
> 制限する。自己署名 certificate を client に信頼させる必要がある。前段 proxy、firewall、
> Entra、backup、rate limit は別途設定する。

## 共通の事前準備

1. Lore Server と互換性があり、Entra の `response_mode=query` と以下の設定 schema を
   持つ bridge revision を選ぶ。管理 endpoint が `/admin` と `/admin/` 以下であることも
   revision ごとに確認する。
2. [service user](../../lore/setup/lore-auth-bridge/002-service-user.md) の `lore` user と
   group、secret 保存用の `/etc/lore/secrets` directory を用意する。既存 user や
   directory の用途・権限を変更前に確認する。Ansible を使う場合、リンク先の directory
   一括作成 command は実行せず、`/datadrive/lore/auth` は作らない。
3. [Entra application](../../lore/setup/lore-auth-bridge/005-entra.md) を準備し、
   redirect URI に `https://<SERVER_IP>:8080/auth/entra/callback` を登録する。client
   secret は事前に `/etc/lore/secrets/entra-client-secret` に保存し、`root:lore`、
   mode `0640` として service user から読めるようにする。値を vars、command 引数、
   shell history、ログ、image、source control に入れない。
4. `/datadrive` に永続的な local block storage を mount し、
   `findmnt --mountpoint /datadrive` で意図した device を確認する。SQLite に NFS、SMB、
   object storage は使わない。mount point の存在だけでは device の正しさは保証できない。
5. nginx 1.25.1 以降、OpenSSL、systemd、CA bundle を用意する。nginx で見える送信元 IP
   を確認し、Lore Server と管理者それぞれに必要最小限の IPv4 CIDR を決める。

## Ansible: host-native

Ansible controller と対象 Ubuntu host を用意する。controller に `ansible-core`、
host に Python 3、`runuser`、`findmnt` を用意する。controller の環境に秘密を含まない
bridge source を用意し、対象 host と互換のある Linux binary を build する。

```bash
cd "$HOME/src/lore-auth-bridge"
git checkout --detach <BRIDGE_REVISION>
git status --short
git rev-parse HEAD
cargo build --locked --release -p lore-auth-server -p lore-authctl
sha256sum target/release/lore-auth-server target/release/lore-authctl
```

clean な checkout、revision、binary の architecture と実行環境の互換性を確認する。
[inventory.example.yml](inventory.example.yml) と [vars.example.yml](vars.example.yml) を
repository の外にコピーして編集し、`bridge_binary_dir` に **controller 上の** release
directory の絶対 path を設定する。vars に secret の値を入れない。

```bash
ansible-playbook -i /path/to/inventory.yml \
  scripts/lore-auth-bridge/install.yml -e @/path/to/vars.yml --syntax-check
ansible-playbook -i /path/to/inventory.yml \
  scripts/lore-auth-bridge/install.yml -e @/path/to/vars.yml --ask-become-pass
```

repository root で実行する。SSH / sudo の認証方法は環境に合わせる。`--check` は初期化を
検証できないため使用できない。複数台を同時に構築せず、inventory に対象 host を 1 台だけ
指定する。

- 既存の bridge binary、設定、certificate、trust bundle、unit、nginx site、data
  directory があれば開始前に中止する。既存の親 directory の permission は変更しない。
- `/opt/lore` に binary、設定と自己署名 certificate、OS CA と certificate を合わせた
  trust bundle を作る。`/datadrive/lore/auth` に空の DB と JWT 署名鍵を作る。
- nginx の `/admin`、`/admin/` 以下と ReBAC を指定送信元と loopback に制限し、
  nginx から bridge への gRPC TLS 証明書を検証する。`nginx -t` を実行する。
- nginx site の配置後に失敗した場合、この実行で作った site と symlink を取り除く。
  その他の file、DB、鍵、directory は残る。中断や接続断の場合は site も残り得る。
  サービスを起動せず、残ったものと所有者を確認してから対処する。自動復旧・上書きはしない。
- service の停止・起動・有効化、nginx の reload は行わない。

成功後、[systemd と初期化](../../lore/setup/lore-auth-bridge/008-systemd.md)に従い権限を
確認し、管理者が `systemctl daemon-reload` と起動を行う。`init-db` と `key generate` は
実行済みのため再実行しない。nginx が既に稼働中の場合は、設定確認後に管理者が
`sudo systemctl reload nginx` を実行して新しい site を反映する。
[受入確認](../../lore/setup/lore-auth-bridge/009-acceptance.md)
に加え、許可外 network から管理 UI / API と ReBAC が拒否されること、許可された管理者の
login と操作を検証する。管理 UI の利用には別途
[管理者 user と Entra identity の登録](../../lore/setup/lore-auth-bridge/010-admin-user-setup.md)
が必要。

Ubuntu 上で `python3 scripts/lore-auth-bridge/test_install.py` を実行すると、一時 directory
と command stub を使って新規構築、既存 state の拒否、nginx エラー時の後始末、CIDR の検証を
確認する。Ansible と OpenSSL が必要。実サービスには接続しない。

## Dockerfile: 別の配置方式

Dockerfile は bridge source repository を build context とし、server と管理 CLI のみを
含む。DB、JWT 署名鍵、TLS 鍵、設定、Entra secret は image に入れない。build context を
丸ごと daemon に渡すため、秘密や未追跡 file を含まない **専用の空 directory** に、
確認済み revision の tracked source だけを展開する。以下の `$SETUP_REPO` はこの
repository の絶対 path、`$BRIDGE_SOURCE` は bridge checkout、`$BUILD_CONTEXT` は
空の staging directory。

```bash
git -C "$BRIDGE_SOURCE" archive <BRIDGE_REVISION> | tar -x -C "$BUILD_CONTEXT"
docker build -f "$SETUP_REPO/scripts/lore-auth-bridge/Dockerfile" \
  -t lore-auth-bridge:<TAG> "$BUILD_CONTEXT"
```

build・実行 image の基底は構築記録に合わせた `ubuntu:26.04`。build stage には
`rustup` で Rust 1.99.1 と build 用 package を導入する。選択した bridge revision との
互換性を確認する。再現性や供給元を固定する必要がある運用では、Ubuntu image の digest と
package の取得元・version も検証・固定する。build 後の staging directory は内容を確認して
管理者が片付ける。

container の設定、certificate、trust bundle、secret、空の永続 data directory は
[構築手順](../../lore/setup/lore-auth-bridge/README.md)に従い、Ansible と独立に用意する。
host-native の bridge unit の作成・起動と、host の CLI による初期化は行わない。
nginx は [template](templates/nginx.conf.j2) の 4 変数を実際の値に置き換えて配置し、
`nginx -t` を通す。手動手順の nginx 例だけでは管理 UI の送信元制限が含まれない。
設定の絶対 path は次の bind mount と一致させる。image は non-root で動くため、host の
`lore` user と group の numeric ID で実行し、必要な file はその ID から読めるようにする。
以下は Linux host networking と、同一 host の nginx を使う例。host networking では
設定の `127.0.0.1` は host の loopback を指す。他方式では listener、即時 peer の CIDR、
port 公開、proxy の TLS と制限を再設計する。

```bash
docker_args=(
  --rm --network host --read-only --tmpfs /tmp
  --user "$(id -u lore):$(getent group lore | cut -d: -f3)"
  --mount type=bind,src=/opt/lore/config,dst=/opt/lore/config,readonly
  --mount type=bind,src=/opt/lore/certs,dst=/opt/lore/certs,readonly
  --mount type=bind,src=/etc/lore/secrets,dst=/etc/lore/secrets,readonly
  --mount type=bind,src=/datadrive/lore/auth,dst=/datadrive/lore/auth
  --env SSL_CERT_FILE=/opt/lore/certs/lore-auth-trust-bundle.pem
)
docker run "${docker_args[@]}" --entrypoint /usr/local/bin/lore-authctl \
  lore-auth-bridge:<TAG> --config /opt/lore/config/lore-auth.yaml init-db
docker run "${docker_args[@]}" --entrypoint /usr/local/bin/lore-authctl \
  lore-auth-bridge:<TAG> --config /opt/lore/config/lore-auth.yaml \
  key generate --kid lore-entra-01
```

新規の空 data directory に対してだけ初期化する。既存 DB や鍵に対して実行しない。
実際の `active_kid` と `--kid` を一致させる。失敗時は残った state を確認する。
初期化後、管理者が bridge を起動する。

```bash
docker run "${docker_args[@]}" --name lore-auth \
  lore-auth-bridge:<TAG> --config /opt/lore/config/lore-auth.yaml
```

これは foreground の例であり、自動起動、更新、backup を設定しない。nginx の起動と
受入確認は管理者が行う。secret や鍵が image layer、build context、ログに含まれない
ことを運用時にも確認する。
