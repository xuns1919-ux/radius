#!/bin/sh
# 读当前感觉。先 export RADIUS_API_TOKEN，远程部署时再 export RADIUS_MCP_URL。
# 用法：sh examples/curl-get.sh
set -eu
: "${RADIUS_API_TOKEN:?请先 export RADIUS_API_TOKEN=你的 token}"
URL="${RADIUS_MCP_URL:-http://127.0.0.1:28102/mcp}"
curl -s -X POST "$URL" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $RADIUS_API_TOKEN" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"radius_get","arguments":{}}}'
echo
