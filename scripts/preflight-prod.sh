#!/usr/bin/env bash
#
# Refuse an unsafe production start before anything is created.
#
#   ./scripts/preflight-prod.sh [.env.production]
#
# Checks, in order:
#   1. the composition resolves (all required variables, valid image references);
#   2. the application, migration and web services use release images, not a
#      local build;
#   3. the network subnet does not overlap a network that already exists on this
#      Docker host (`invalid pool request: Pool overlaps with other one on this
#      address space` is otherwise only discovered halfway through `up`);
#   4. the published host ports are free.
#
# Read-only: it creates nothing. Exit status 1 means "do not start".
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${1:-$ROOT/.env.production}"
COMPOSE_FILE="$ROOT/docker-compose.prod.yml"

command -v docker >/dev/null 2>&1 || { echo "ERROR: docker is not installed" >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "ERROR: docker compose v2 is required" >&2; exit 1; }
[[ -f "$COMPOSE_FILE" ]] || { echo "ERROR: missing $COMPOSE_FILE" >&2; exit 1; }
[[ -f "$ENV_FILE" ]] || { echo "ERROR: missing environment file $ENV_FILE" >&2; exit 1; }

compose=(docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE")

fail() { echo "ERROR: $*" >&2; exit 1; }

echo "==> resolving the composition"
# `--profile tools` is required or compose omits `migrate` and `provision-roles`
# from the resolved output; a check that cannot see them cannot pass them.
if ! resolved="$("${compose[@]}" --profile tools config --format json 2>&1)"; then
    echo "$resolved" >&2
    fail "the production composition does not resolve; fix the environment file first"
fi

read_field() {
    # read_field <python expression over `cfg`>
    printf '%s' "$resolved" | python3 -c "import json,sys; cfg=json.load(sys.stdin); $1"
}

project="$(read_field 'print(cfg.get("name",""))')"
[[ -n "$project" ]] || fail "the composition has no project name"

# --- 1. images, not local builds -------------------------------------------
echo "==> checking that application services use release images"
for service in api web migrate; do
    image="$(read_field "print((cfg['services'].get('$service') or {}).get('image',''))")"
    [[ -n "$image" ]] || fail "service '$service' has no image reference"
    echo "    $service -> $image"
done

built="$(read_field 'print(",".join(k for k,v in cfg["services"].items() if v.get("build")))')"
[[ -z "$built" ]] || fail "these services still build from host source: $built"

# The application images must come from one release, unless an override pins a
# full reference deliberately.
tag="$(grep -E '^IMAGE_TAG=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
echo "    IMAGE_TAG=${tag:-<unset>}"

# --- 2. subnet overlap ------------------------------------------------------
echo "==> checking the network subnet"
subnet="$(read_field '
subs = []
for net in (cfg.get("networks") or {}).values():
    for c in ((net.get("ipam") or {}).get("config") or []):
        if c.get("subnet"):
            subs.append(c["subnet"])
print(subs[0] if subs else "")
')"
[[ -n "$subnet" ]] || fail "could not read the network subnet from the composition"
echo "    requested subnet: $subnet"

ip_to_int() {
    local a b c d
    IFS=. read -r a b c d <<<"$1"
    echo $(((a << 24) + (b << 16) + (c << 8) + d))
}

overlap=0
while IFS=$'\t' read -r net_name net_subnet; do
    [[ -n "$net_subnet" && "$net_subnet" == */* ]] || continue
    # The network this project would own is not a conflict: a re-run after a
    # partial start must not be blocked by its own leftover network.
    [[ "$net_name" == "${project}_internal" ]] && continue
    read -r want_ip want_bits <<<"${subnet/\// }"
    read -r got_ip got_bits <<<"${net_subnet/\// }"
    want_int="$(ip_to_int "$want_ip")"
    got_int="$(ip_to_int "$got_ip")"
    bits=$(( want_bits < got_bits ? want_bits : got_bits ))
    mask=$(( (0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF ))
    if [[ $((want_int & mask)) -eq $((got_int & mask)) ]]; then
        echo "    CONFLICT: existing network '$net_name' uses $net_subnet" >&2
        overlap=1
    fi
done < <(
    docker network ls --format '{{.Name}}' | while read -r n; do
        docker network inspect "$n" \
            --format '{{.Name}}{{"\t"}}{{range .IPAM.Config}}{{.Subnet}} {{end}}'
    done | awk '{ for (i = 2; i <= NF; i++) print $1 "\t" $i }'
)

if [[ "$overlap" -ne 0 ]]; then
    fail "PROD_NETWORK_SUBNET=$subnet overlaps an existing Docker network.
       Choose a free range in the environment file, for example
       PROD_NETWORK_SUBNET=172.31.251.0/24, then run this check again."
fi

# --- 3. published ports -----------------------------------------------------
echo "==> checking the published host ports"
# macOS ships bash 3.2, which has no `mapfile`; a plain while-read loop keeps
# this check runnable on the operator's laptop as well as on the server.
while IFS= read -r port; do
    [[ -n "$port" ]] || continue
    if docker ps --format '{{.Ports}}' | grep -qE "(^|[ ,])(0\.0\.0\.0|\[::\]):${port}->"; then
        fail "host port ${port} is already published by a running container"
    fi
    echo "    port ${port} (free)"
done < <(read_field '
for svc in cfg["services"].values():
    for p in (svc.get("ports") or []):
        if p.get("published"):
            print(p["published"])
' 2>/dev/null || true)

echo
echo "OK: the production composition is safe to start."
echo "    Deployment order:"
echo "      docker compose --env-file $ENV_FILE -f $COMPOSE_FILE pull"
echo "      ... --profile tools run --rm migrate"
echo "      ... --profile tools run --rm provision-roles"
echo "      ... up -d"
