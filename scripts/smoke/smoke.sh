#!/usr/bin/env bash
set -u
API="${API:?set API}"
KEY="${KEY:?set KEY}"
H_KEY="X-API-Key"
J="Content-Type: application/json"

echo "== 1. Health =="
curl -s -o /dev/null -w "%{http_code}\n" "$API/"

echo "== 2. Submit report =="
RESP=$(curl -s -X POST "$API/api/v1/incidents" -H "$J" -d @report.json)
ID=$(echo "$RESP" | python3 -c "import sys,json; print(json.load(sys.stdin)['id'])")
echo "ID=$ID"
[ -z "$ID" ] && { echo "No ID, stopping"; exit 1; }

echo "== 3. Analyze / prioritize / recommend =="
for step in analyze prioritize recommend; do
  curl -s -o /dev/null -w "$step: %{http_code}\n" -X POST "$API/api/v1/incidents/$ID/$step"
done

echo "== 4. Approval WITHOUT key (expect 401/403) =="
curl -s -o /dev/null -w "%{http_code}\n" -X POST "$API/api/v1/incidents/$ID/approval" \
  -H "$J" -d @approval.json

echo "== 5. Approval WITH key (expect 200) =="
curl -s -w "\n%{http_code}\n" -X POST "$API/api/v1/incidents/$ID/approval" \
  -H "$J" -H "$H_KEY: $KEY" -d @approval.json

echo "== 6. Create task (needs APPROVED; expect 200) =="
curl -s -w "\n%{http_code}\n" -X POST "$API/api/v1/incidents/$ID/tasks" -H "$H_KEY: $KEY"

echo "== 7. Evidence upload, JSON/base64 =="
B64=$(base64 -w0 test.png 2>/dev/null || base64 test.png)
curl -s -w "\n%{http_code}\n" -X POST "$API/api/v1/evidence/upload-json/$ID" \
  -H "Content-Type: application/json" \
  -d "{\"filename\":\"test.png\",\"content_type\":\"image/png\",\"content_base64\":\"$B64\"}"

echo "== 8. Evidence upload, multipart =="
curl -s -w "\n%{http_code}\n" -X POST "$API/api/v1/evidence/upload/$ID" -F "file=@test.png;type=image/png"

echo "== 9. Presigned URL =="
# use the s3_key returned by step 7 or 8; it should look like evidence/$ID/...
curl -s -w "\n%{http_code}\n" "$API/api/v1/evidence/presigned-url?s3_key=<key from step 7>"
curl -s -o /dev/null -w "arbitrary key: %{http_code}\n" "$API/api/v1/evidence/presigned-url?s3_key=archives/anything.json"

echo "== 10. Resolve, verify, archive (with key) =="
curl -s -w "\n%{http_code}\n" -X POST "$API/api/v1/incidents/$ID/resolve" -H "$J" -H "$H_KEY: $KEY" -d @resolve.json
curl -s -w "\n%{http_code}\n" -X POST "$API/api/v1/incidents/$ID/verify"  -H "$J" -H "$H_KEY: $KEY" -d @verify.json
curl -s -w "\n%{http_code}\n" -X POST "$API/api/v1/incidents/$ID/archive" -H "$H_KEY: $KEY"

echo "== 11. Archive WITHOUT key (expect 401/403) =="
curl -s -o /dev/null -w "%{http_code}\n" -X POST "$API/api/v1/incidents/$ID/archive"
