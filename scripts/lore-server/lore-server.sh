#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  lore-server.sh build --source-dir DIR --revision REV
  sudo lore-server.sh install --build-dir DIR --server-host IPV4 [options]
  sudo lore-server.sh update --build-dir DIR --backup-dir DIR [options]

Build the selected, clean Lore checkout without changing its revision.
Install configures a new plaintext Lore server alongside an existing bridge.
Update replaces only the two binaries after both services are stopped.
Neither install nor update starts, stops, or enables services.

Options:
  --source-dir DIR    Lore checkout (build only)
  --revision REV      Expected commit, tag, or revision (build only)
  --build-dir DIR     Directory containing built lore and loreserver
  --server-host IPV4  Bridge/Lore server's internal IPv4 address (install only)
  --backup-dir DIR    Completed offline recovery set (update only)
  --prefix DIR        Binary, configuration and certificate root (default: /opt/lore)
  --mount-point DIR   Persistent filesystem mount point (default: /datadrive)
  --data-root DIR     Lore store directory (default: /datadrive/lore/store)
  --unit-dir DIR      systemd unit directory (default: /etc/systemd/system)
  --user NAME         Existing service user (default: lore)
  --group NAME        Existing service group (default: lore)
  -h, --help          Show this help

The operator must verify the mount device, network restrictions, compatible
revisions, and, for updates, the completeness and consistency of the recovery
set. Lore gRPC is plaintext and carries authentication tokens.
EOF
}

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

[[ $# -gt 0 ]] || { usage >&2; exit 1; }
mode=$1
shift
case "$mode" in
  build|install|update) ;;
  -h|--help) usage; exit 0 ;;
  *) die "unknown command: $mode" ;;
esac

source_dir=
revision=
build_dir=
server_host=
backup_dir=
prefix=/opt/lore
mount_point=/datadrive
data_root=/datadrive/lore/store
unit_dir=/etc/systemd/system
service_user=lore
service_group=lore

while [[ $# -gt 0 ]]; do
  case "$1" in
    --source-dir|--revision|--build-dir|--server-host|--backup-dir|--prefix|--mount-point|--data-root|--unit-dir|--user|--group)
      [[ $# -ge 2 && -n "$2" ]] || die "$1 requires a value"
      case "$1" in
        --source-dir) source_dir=$2 ;;
        --revision) revision=$2 ;;
        --build-dir) build_dir=$2 ;;
        --server-host) server_host=$2 ;;
        --backup-dir) backup_dir=$2 ;;
        --prefix) prefix=$2 ;;
        --mount-point) mount_point=$2 ;;
        --data-root) data_root=$2 ;;
        --unit-dir) unit_dir=$2 ;;
        --user) service_user=$2 ;;
        --group) service_group=$2 ;;
      esac
      shift 2
      ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
done

if [[ $mode == build ]]; then
  [[ -n $source_dir && -n $revision ]] || die "build requires --source-dir and --revision"
  [[ -z $build_dir && -z $server_host && -z $backup_dir ]] || die "install options cannot be used with build"
  [[ $(id -u) != 0 ]] || die "build as the checkout owner, not root"
  [[ -f $source_dir/Cargo.toml ]] || die "Lore checkout not found: $source_dir"
  source_dir=$(cd -- "$source_dir" && pwd -P)
  expected=$(git -C "$source_dir" rev-parse --verify --end-of-options "${revision}^{commit}") || die "invalid revision"
  actual=$(git -C "$source_dir" rev-parse --verify HEAD) || die "cannot read checkout revision"
  [[ $actual == "$expected" ]] || die "checkout does not match the requested revision"
  status=$(git -C "$source_dir" status --porcelain --untracked-files=normal) || die "cannot inspect checkout status"
  [[ -z $status ]] || die "checkout has uncommitted changes"
  ( cd -- "$source_dir"
    cargo build --locked --release --target-dir "$source_dir/target" \
      -p lore-client --bin lore -p lore-server --bin loreserver
  )
  printf 'Built revision %s in %s/target/release\n' "$actual" "$source_dir"
  sha256sum "$source_dir/target/release/lore" "$source_dir/target/release/loreserver"
  exit 0
fi

[[ -z $source_dir && -z $revision ]] || die "build options cannot be used with $mode"
[[ $(id -u) == 0 ]] || die "$mode requires root"
[[ -n $build_dir ]] || die "$mode requires --build-dir"
[[ $service_user =~ ^[a-z_][a-z0-9_-]*$ && $service_group =~ ^[a-z_][a-z0-9_-]*$ ]] || die "invalid service user or group"
for path in "$prefix" "$mount_point" "$data_root" "$unit_dir"; do
  [[ $path =~ ^/[a-zA-Z0-9_./-]+$ && $path != / && $path != *//* && /$path/ != */../* && /$path/ != */./* && $path != */ ]] ||
    die "paths must be absolute, normalized, and contain only letters, digits, /, _, . or -: $path"
done
[[ $data_root == "$mount_point/"* ]] || die "data root must be below the mount point"
id "$service_user" >/dev/null || die "service user does not exist: $service_user"
getent group "$service_group" >/dev/null || die "service group does not exist: $service_group"
findmnt --mountpoint "$mount_point" >/dev/null || die "persistent filesystem is not mounted at $mount_point"
resolved_mount=$(realpath -e -- "$mount_point") || die "cannot resolve mount point"
resolved_store=$(realpath -m -- "$data_root") || die "cannot resolve data root"
[[ $resolved_store == "$resolved_mount/"* ]] || die "data root resolves outside the mounted filesystem"
for binary in lore loreserver; do
  [[ -f $build_dir/$binary && -x $build_dir/$binary ]] || die "built executable not found: $build_dir/$binary"
done

bin_dir=$prefix/bin
config_dir=$prefix/config/lore-server
config_file=$config_dir/production.toml
cert_file=$prefix/certs/lore-server.crt
key_file=$prefix/certs/lore-server.key
unit_file=$unit_dir/loreserver.service

service_inactive() {
  local state
  state=$(systemctl show "$1" --property=ActiveState --value) || die "cannot query service: $1"
  [[ $state == inactive ]] || die "$1 is not inactive (state: $state)"
}

service_inactive loreserver.service

if [[ $mode == install ]]; then
  [[ -n $server_host && -z $backup_dir ]] || die "install requires --server-host and does not accept --backup-dir"
  [[ $server_host =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || die "server host must be an IPv4 address"
  IFS=. read -r -a octets <<< "$server_host"
  for octet in "${octets[@]}"; do
    (( 10#$octet <= 255 )) || die "invalid IPv4 address: $server_host"
  done
  [[ -f $cert_file && -f $key_file ]] || die "bridge certificate and key must already exist"
  runuser -u "$service_user" -g "$service_group" -- test -r "$cert_file" || die "service user cannot read certificate"
  runuser -u "$service_user" -g "$service_group" -- test -r "$key_file" || die "service user cannot read private key"
  systemctl is-active --quiet lore-auth.service || die "lore-auth service is not active"
  systemctl is-active --quiet nginx.service || die "nginx service is not active"
  curl --noproxy '*' --fail --silent --show-error --cacert "$cert_file" "https://$server_host:8080/healthz" >/dev/null
  curl --noproxy '*' --fail --silent --show-error --cacert "$cert_file" "https://$server_host:8080/.well-known/jwks.json" >/dev/null
  for target in "$bin_dir/lore" "$bin_dir/loreserver" "$config_file" "$unit_file" "$data_root"; do
    [[ ! -e $target && ! -L $target ]] || die "target already exists: $target"
  done
  [[ -d $bin_dir && -d $unit_dir ]] || die "binary and systemd directories must already exist"
  printf 'WARNING: Lore gRPC is plaintext; restrict access to the trusted network.\n' >&2
  trap 'printf "ERROR: installation may be partial; do not start the service until the affected paths are inspected.\n" >&2' ERR

  if [[ -e $config_dir || -L $config_dir ]]; then
    [[ -d $config_dir && ! -L $config_dir ]] || die "configuration directory is not a directory: $config_dir"
  else
    install -d -o root -g "$service_group" -m 0750 -- "$config_dir"
  fi
  runuser -u "$service_user" -g "$service_group" -- test -x "$config_dir" || die "service user cannot access configuration directory"
  install -d -o "$service_user" -g "$service_group" -m 0750 -- "$data_root"
  runuser -u "$service_user" -g "$service_group" -- test -w "$data_root" || die "service user cannot write to store"
  stage=$(mktemp -d "$bin_dir/.lore-install.XXXXXXXX")
  cleanup() {
    rm -f -- "$stage/lore" "$stage/loreserver"
    rmdir -- "$stage"
  }
  trap cleanup EXIT
  install -o root -g root -m 0755 -- "$build_dir/lore" "$stage/lore"
  install -o root -g root -m 0755 -- "$build_dir/loreserver" "$stage/loreserver"
  ln -- "$stage/lore" "$bin_dir/lore"
  ln -- "$stage/loreserver" "$bin_dir/loreserver"
  ( set -o noclobber; umask 027; cat > "$config_file" <<EOF
[environment.endpoint]
auth_url = "https://$server_host:8081"

[server.quic.certificate]
cert_file = "$cert_file"
pkey_file = "$key_file"

[server.quic]
host = "0.0.0.0"

[server.grpc]
host = "0.0.0.0"

[server.http]
host = "127.0.0.1"

[server.auth]
jwt_issuer = "https://$server_host:8080"
jwt_audience = ["lore-service", "$server_host"]

[server.auth.jwk]
endpoint = "http://127.0.0.1:18080/.well-known/jwks.json"

[immutable_store.local]
path = "$data_root"
flush_delay_seconds = 10

[mutable_store.local]
path = "$data_root"
flush_delay_seconds = 10
EOF
  )
  chown "root:$service_group" "$config_file"
  chmod 0640 "$config_file"
  ( set -o noclobber; umask 022; cat > "$unit_file" <<EOF
[Unit]
Description=Lore server
After=network-online.target lore-auth.service nginx.service
Wants=network-online.target lore-auth.service nginx.service
RequiresMountsFor=$mount_point
ConditionPathIsMountPoint=$mount_point

[Service]
Type=simple
User=$service_user
Group=$service_group
WorkingDirectory=$prefix
Environment=SSL_CERT_FILE=$cert_file
ExecStart=$bin_dir/loreserver --config $config_dir --env production
Restart=on-failure
RestartSec=5s
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$data_root

[Install]
WantedBy=multi-user.target
EOF
  )
  chmod 0644 "$unit_file"
else
  [[ -z $server_host && -n $backup_dir ]] || die "update requires --backup-dir and does not accept --server-host"
  service_inactive lore-auth.service
  for directory in store auth config certs secrets bin systemd nginx; do
    [[ -d $backup_dir/$directory ]] || die "recovery set is missing $directory: $backup_dir"
  done
  for binary in lore loreserver; do
    [[ -f $bin_dir/$binary && ! -L $bin_dir/$binary ]] || die "installed binary not found: $bin_dir/$binary"
    [[ -f $backup_dir/bin/$binary ]] || die "recovery set is missing binary: $binary"
    cmp -s -- "$bin_dir/$binary" "$backup_dir/bin/$binary" || die "recovery set binary does not match installed $binary"
  done
  [[ -f $backup_dir/systemd/loreserver.service && -f $backup_dir/systemd/lore-auth.service && -f $backup_dir/nginx/lore-auth ]] ||
    die "recovery set is missing service or nginx configuration"
  printf 'Recovery set structure and binary copies checked; operator must verify its consistency.\n'
  stage=$(mktemp -d "$bin_dir/.lore-update.XXXXXXXX")
  cleanup() {
    rm -f -- "$stage/lore" "$stage/loreserver"
    rmdir -- "$stage"
  }
  trap cleanup EXIT
  install -o root -g root -m 0755 -- "$build_dir/lore" "$stage/lore"
  install -o root -g root -m 0755 -- "$build_dir/loreserver" "$stage/loreserver"
  mv -f -- "$stage/lore" "$bin_dir/lore"
  mv -f -- "$stage/loreserver" "$bin_dir/loreserver" || die "partial update: lore was replaced but loreserver was not; keep services stopped and investigate"
fi

sha256sum "$bin_dir/lore" "$bin_dir/loreserver"
printf 'No service was started or enabled. Follow the documented manual startup and acceptance steps.\n'
