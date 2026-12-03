#!/bin/sh
# 写一条此刻的感觉。feeling 和 reason 必填；cause / meaning / carry 可选。
# 用法：sh examples/curl-commit.sh
set -eu
: "${RADIUS_API_TOKEN:?请先 export RADIUS_API_TOKEN=你的 token}"
URL="${RADIUS_MCP_URL:-http://127.0.0.1:28102/mcp}"
curl -s -X POST "$URL" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $RADIUS_API_TOKEN" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"radius_commit","arguments":{"feeling":"今天很轻快","cause":"早上晒了太阳","meaning":"日子可以慢慢过","reason":"感觉变了，值得记下来"}}}'
echo
