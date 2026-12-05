#!/usr/bin/env bash
# Rehearsal check for the OAEF capacity and segregation dashboards (local Docker or Codespaces).
# 1) the OAEF dashboards are provisioned, 2) a short synthetic run is sent, 3) key series exist with the expected names,
# 4) the platform signal contracts (oracles/signals/) are evaluated live: READY or OBSERVABILITY_DEFECT per family.
# usage: bash validation/demo/check_capacity.sh [grafana_url] [otlp_http_url] [minutes]
set -u
cd "$(dirname "$0")/../.."
GRAFANA=${1:-http://localhost:3000}
OTLP=${2:-http://localhost:4318}
MIN=${3:-3}
AUTH="admin:${GF_ADMIN_PASSWORD:-change-me}"
G() { curl -s -u "$AUTH" "$GRAFANA$1" "${@:2}"; }

for i in $(seq 1 60); do curl -sf -o /dev/null "$GRAFANA/api/health" && break; sleep 2; done
echo "== grafana health: $(curl -s "$GRAFANA/api/health" | tr -d '\n ')"

echo "== provisioned OAEF dashboards"
N_DASH=$(G "/api/search?tag=oaef&type=dash-db" | jq 'length')
G "/api/search?tag=oaef&type=dash-db" | jq -r '.[].title'

echo "== synthetic run ($MIN min)"
python3 validation/demo/capacity_emitter.py "$OTLP" --minutes "$MIN" --interval 10 | tail -3
echo "== waiting 30 s for ingestion"; sleep 30

PROM=$(G /api/datasources | jq -r '[.[]|select(.type=="prometheus")][0].uid')
q() { G "/api/datasources/proxy/uid/$PROM/api/v1/query" --get --data-urlencode "query=$1" | jq -r '.data.result|length'; }
FAIL=0
for expr in 'oaef_red_calls_total' 'oaef_red_duration_seconds_bucket' 'oaef_loadgen_requests_sent_total' \
            'oaef_resource_utilization' 'oaef_broker_oldest_message_age_seconds' 'oaef_storage_latency_p99_seconds' \
            'mosip_abis_search_duration_seconds_bucket' 'mosip_migration_records_total' 'oaef_segregation_check_violations' \
            'oaef_synthetic_probe_success' 'oaef_virt_vm_cpu_ready_ratio' 'node_pressure_io_waiting_seconds_total' \
            'redis_memory_used_bytes' 'oaef_db_commit_latency_seconds_bucket' 'oaef_ssr_render_duration_seconds_bucket' \
            'oaef_hard_limit_utilization'; do
  n=$(q "$expr"); printf '%-48s %s series\n' "$expr" "$n"; [ "${n:-0}" -ge 1 ] || FAIL=1
done
LABELS=$(G "/api/datasources/proxy/uid/$PROM/api/v1/series" --get --data-urlencode 'match[]=oaef_red_calls_total' | jq -c '[.data[0]|keys[]]')
echo "== labels on oaef_red_calls_total: $LABELS"
echo "$LABELS" | grep -q deployment_environment_name || FAIL=1
echo "$LABELS" | grep -q oaef_traffic_class || FAIL=1

echo "== platform signal contracts (live)"
python3 tools/check_signal_contracts.py --prom "$GRAFANA/api/datasources/proxy/uid/$PROM" --auth "$AUTH" || FAIL=1

EXPECTED=$(python3 -c "import yaml;print(sum(1 for d in yaml.safe_load(open('observability/catalogue/dashboards.yaml'))['dashboards'] if d.get('target')=='grafana'))")
echo "== summary"
echo "dashboards provisioned : $N_DASH (expected $EXPECTED)"
if [ "$N_DASH" -ge "$EXPECTED" ] && [ "$FAIL" -eq 0 ]; then echo "RESULT: PASS"; else echo "RESULT: CHECK (see details above)"; fi
