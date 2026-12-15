#!/usr/bin/env bash
# Usage: ./smoke_test.sh [BASE_URL]     (default http://localhost:8080)
BASE="${1:-http://localhost:8080}"
fail=0
call() {  # name expected_status method path [json]
  local name="$1" want="$2" method="$3" path="$4" data="$5" out code
  if [ -n "$data" ]; then
    out=$(curl -s -w '\n%{http_code}' -X "$method" "$BASE$path" -H 'Content-Type: application/json' -d "$data")
  else
    out=$(curl -s -w '\n%{http_code}' -X "$method" "$BASE$path")
  fi
  code=$(echo "$out" | tail -n1)
  echo "== $name -> HTTP $code (want $want)"; echo "$out" | sed '$d' | head -c 700; echo
  [ "$code" = "$want" ] || fail=1
}
call "1 healthz" 200 GET /v1/healthz
call "2 metadata" 200 GET /v1/metadata
call "3a context category" 200 POST /v1/context '{"scope":"category","context_id":"dentists","version":1,"payload":{"slug":"dentists","voice":{"tone":"peer_clinical","vocab_taboo":["miracle"],"salutation_examples":["Dr. {first_name}"]},"peer_stats":{"avg_ctr":0.03},"digest":[]},"delivered_at":"2026-04-26T10:00:00Z"}'
call "3b context merchant" 200 POST /v1/context '{"scope":"merchant","context_id":"m_smoke","version":1,"payload":{"merchant_id":"m_smoke","category_slug":"dentists","identity":{"name":"Smoke Dental","owner_first_name":"Asha","languages":["en"]},"performance":{"views":1000,"calls":20,"ctr":0.02},"offers":[]},"delivered_at":"2026-04-26T10:00:00Z"}'
call "3c context trigger" 200 POST /v1/context '{"scope":"trigger","context_id":"t_smoke","version":1,"payload":{"id":"t_smoke","scope":"merchant","kind":"perf_dip","merchant_id":"m_smoke","customer_id":null,"payload":{"metric":"calls","delta_pct":-0.4,"window":"7d"},"urgency":3,"suppression_key":"perf_dip:m_smoke:w1","expires_at":"2026-12-31T00:00:00Z"},"delivered_at":"2026-04-26T10:00:00Z"}'
call "3d context same version again (stale)" 409 POST /v1/context '{"scope":"merchant","context_id":"m_smoke","version":1,"payload":{},"delivered_at":"2026-04-26T10:00:00Z"}'
call "3e context bad scope" 400 POST /v1/context '{"scope":"bogus","context_id":"x","version":1,"payload":{}}'
call "4 tick" 200 POST /v1/tick '{"now":"2026-04-26T10:35:00Z","available_triggers":["t_smoke"]}'
call "5 reply (intent)" 200 POST /v1/reply '{"conversation_id":"conv_m_smoke_t_smoke","merchant_id":"m_smoke","customer_id":null,"from_role":"merchant","message":"Ok lets do it","received_at":"2026-04-26T10:40:00Z","turn_number":2}'
call "6 teardown (optional, wipes state)" 200 POST /v1/teardown
[ "$fail" = 0 ] && echo "SMOKE TEST: ALL OK" || { echo "SMOKE TEST: FAILURES"; exit 1; }
