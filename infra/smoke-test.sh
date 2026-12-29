#!/bin/sh
# Reads the example on a running server with LOGIN=none:
#   infra/smoke-test.sh http://localhost:8090
# or also signs in, with the stand-in for Microsoft, see infra/test-login.yml:
#   infra/smoke-test.sh http://localhost:8090 http://localhost:8765
set -eu
page="$1"
microsoft="${2:-}"
api="$page/api/v1"
field() { python3 -c "import json, sys; print(json.load(sys.stdin)['$1'])"; }

curl --fail --silent "$page/" > /dev/null
code="$(curl -s -o /dev/null -w '%{http_code}' -H 'Origin: http://evil.example' -X POST "$api/projects/example")"
test "$code" = 403
ann="Cookie: none=1"
if test "$microsoft"; then
  code="$(curl -s -o /dev/null -w '%{http_code}' -H "Origin: $page" -X POST "$api/projects/example")"
  test "$code" = 401
  ann="Cookie: $(python3 "$(dirname "$0")/sign-in.py" "$page" "$microsoft" Ann)"
  bob="Cookie: $(python3 "$(dirname "$0")/sign-in.py" "$page" "$microsoft" Bob)"
fi
id="$(curl --fail --silent -H "$ann" -H "Origin: $page" -X POST "$api/projects/example" | field id)"
for _ in $(seq 60); do
  status="$(curl --fail --silent -H "$ann" "$api/projects/$id" | field status)"
  test "$status" = working || break
  sleep 1
done
test "$status" = ready
for kind in xlsx docx json; do
  curl --fail --silent -H "$ann" -o "/tmp/doc-parse-example.$kind" "$api/projects/$id/variants/beta/export/$kind"
  test -s "/tmp/doc-parse-example.$kind"
done
if test "$microsoft"; then
  code="$(curl -s -o /dev/null -w '%{http_code}' -H "$bob" "$api/projects/$id")"
  test "$code" = 404
  curl --fail --silent -o /dev/null -H "$ann" -H "Origin: $page" -H 'Content-Type: application/json' -X PUT -d '{"shared": true}' "$api/projects/$id/shared"
  curl --fail --silent -o /dev/null -H "$bob" "$api/projects/$id"
fi
arxml="$(curl --fail --silent -H "$ann" "$api/projects/$id/arxml/rows?kind=Com/ComConfig/ComSignal")"
row="$(echo "$arxml" | python3 -c "import json, sys; r = json.load(sys.stdin)['rows'][0]; print(json.dumps({'action': 'set', 'targets': [{k: r[k] for k in ('file', 'print', 'number')}], 'values': {'ComBitSize': ['9']}}))")"
curl --fail --silent -H "$ann" -o /dev/null -H "Origin: $page" -H 'Content-Type: application/json' -X POST -d "$row" "$api/projects/$id/arxml"
curl --fail --silent -H "$ann" -o /tmp/doc-parse-arxml.zip "$api/projects/$id/arxml/download"
python3 -c "import zipfile; assert b'<VALUE>9</VALUE>' in b''.join(map((z := zipfile.ZipFile('/tmp/doc-parse-arxml.zip')).read, z.namelist()))"
said='[{"kind": "Overview.Events", "subject": "TEST", "print": "0123456789abcdef", "state": "ok"}]'
curl --fail --silent -H "$ann" -o /dev/null -H "Origin: $page" -H 'Content-Type: application/json' -X PUT -d "$said" \
  "$api/projects/$id/compare/reviews?a=alpha&b=beta"
curl --fail --silent -H "$ann" "$api/projects/$id/compare/reviews?a=alpha&b=beta" | grep -q TEST
for kind in xlsx docx; do
  curl --fail --silent -H "$ann" -o "/tmp/doc-parse-changes.$kind" "$api/projects/$id/compare/export/$kind?a=alpha&b=beta"
  test -s "/tmp/doc-parse-changes.$kind"
done
curl --fail --silent -H "$ann" -X DELETE "$api/projects/$id"
echo "Everything works."
