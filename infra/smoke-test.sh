#!/bin/sh
# Reads the example on a running server: infra/smoke-test.sh http://localhost:8090
set -eu
page="$1"
api="$page/api/v1"
field() { python3 -c "import json, sys; print(json.load(sys.stdin)['$1'])"; }

curl --fail --silent "$page/" > /dev/null
code="$(curl -s -o /dev/null -w '%{http_code}' -H 'Origin: http://evil.example' -X POST "$api/projects/example")"
test "$code" = 403
id="$(curl --fail --silent -H "Origin: $page" -X POST "$api/projects/example" | field id)"
for _ in $(seq 60); do
  status="$(curl --fail --silent "$api/projects/$id" | field status)"
  test "$status" = working || break
  sleep 1
done
test "$status" = ready
for kind in xlsx docx json; do
  curl --fail --silent -o "/tmp/doc-parse-example.$kind" "$api/projects/$id/variants/beta/export/$kind"
  test -s "/tmp/doc-parse-example.$kind"
done
said='[{"kind": "Overview.Events", "subject": "TEST", "print": "0123456789abcdef", "state": "ok"}]'
curl --fail --silent -o /dev/null -H "Origin: $page" -H 'Content-Type: application/json' -X PUT -d "$said" \
  "$api/projects/$id/compare/reviews?a=alpha&b=beta"
curl --fail --silent "$api/projects/$id/compare/reviews?a=alpha&b=beta" | grep -q TEST
for kind in xlsx docx; do
  curl --fail --silent -o "/tmp/doc-parse-changes.$kind" "$api/projects/$id/compare/export/$kind?a=alpha&b=beta"
  test -s "/tmp/doc-parse-changes.$kind"
done
curl --fail --silent -X DELETE "$api/projects/$id"
echo "Everything works."
