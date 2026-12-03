# 部署计划 — Radius 0.4.0（两把钥匙分开 + OAuth 授权）

> 给实例拥有者看的升级步骤。只在服务器上做，不要在本地包里做。
> 全程只动 `/opt/radius` 的代码文件；下面点名的三个文件一个都不许
> 覆盖：服务器的 `config.json`、`/etc/radius.env`、
> `/etc/emotion-lite.env`。新代码读不到 `config.json` 的 `auth`
> 一节时会用默认 600 秒，不用手动补配置。

## 0. 先确认现状

```bash
ssh root@<服务器地址>
systemctl is-active radius-mcp
curl -s http://127.0.0.1:28102/health
# 应为 active，{"status":"ok","service":"radius"}
cat /opt/radius/VERSION 2>/dev/null || echo "no VERSION file (expected on 0.3.0)"
python3 -c "import json; print(json.load(open('/opt/radius/config.json'))['embedding'])"
# 应为 {'model': 'BAAI/bge-m3', 'provider': 'siliconflow'} —— 这份配置留着不动
```

## 1. 备份

```bash
cp -a /opt/radius /opt/radius-backup-0.3.0
cp -a /etc/radius.env /root/radius.env.backup-0.3.0
ls /opt/radius-backup-0.3.0 | head
# 备份里应有 src/、config.json、data/；回滚时把整个目录拷回去再重启即可
```

## 2. 复制文件（只复制这些）

从本地包 `radius-build/` 传到服务器。新增：`src/auth.py`、
`src/oauth.py`、`DEPLOY-0.4.0.md`（本文档，可传可不传）。
改动：`src/http_server.py`、`src/mcp_server.py`、`src/cli.py`、
`tests/test_auth.py`、`tests/test_mcp.py`、
`tests/test_permissions.py`（新增）、`tests/test_oauth.py`（新增）、
`README.md`、`CHANGELOG.md`、`ACCEPTANCE.md`、`机的说明书.md`、
`VERSION`、`pyproject.toml`、`.env.example`。

**不要复制的**：`config.json`（服务器那份留着，模型和 provider
都在里面）、`src/embedding.py`（没改；服务器那份默认读
`/etc/emotion-lite.env`，发布包默认读 `/etc/radius.env`，两者
不一样，千万别覆盖）、`data/`（生产数据不动）、`.env`（没有也
不新建）。

传完核对：

```bash
ls /opt/radius/src/auth.py /opt/radius/src/oauth.py
cat /opt/radius/VERSION
# 应为 0.4.0
python3 -c "import json; print(json.load(open('/opt/radius/config.json'))['embedding'])"
# 仍为 {'model': 'BAAI/bge-m3', 'provider': 'siliconflow'}
```

## 3. 加机的钥匙（只做一次，值只给拥有者看一次）

```bash
AI_KEY=$(openssl rand -hex 32)
printf 'RADIUS_AI_TOKEN=%s\n' "$AI_KEY" >> /etc/radius.env
chmod 600 /etc/radius.env
grep -c '^RADIUS_AI_TOKEN=' /etc/radius.env
# 应为 1
```

然后把 `$AI_KEY` 的值只给拥有者看一次：她贴进机的客户端（或前端
钥匙页“机的钥匙”那格）当 Bearer token 用。**这个值绝不写进任何
文件、文档、聊天记录或记忆**——看完就忘在终端里，服务器上只有
`/etc/radius.env` 这一处有它。已经有一把主钥匙在
`/etc/radius.env` 里了，不动它。

如果不想现在就配机的钥匙，这一步可以跳过：不配时只有 OAuth 发出
来的访问令牌能当机的钥匙用，主钥匙照常工作。

## 4. 跑测试（在服务器上，部署前先验）

```bash
cd /opt/radius && python3 -W ignore -m unittest discover -s tests
# 应为 Ran 204 tests / OK（含 18 项验收）
```

## 5. 重启服务

```bash
systemctl restart radius-mcp
systemctl is-active radius-mcp
sleep 1
curl -s http://127.0.0.1:28102/health
# {"status":"ok","service":"radius"}
```

## 6. 线上验证（按顺序做，值用环境变量里的真 token）

```bash
cd /opt/radius
OWNER=$(grep '^RADIUS_API_TOKEN=' /etc/radius.env | cut -d= -f2)
AIKEY=$(grep '^RADIUS_AI_TOKEN=' /etc/radius.env | cut -d= -f2)

# 6.1 没 token 返回 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:28102/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
# 应为 401

# 6.2 主钥匙调一次 radius_get，应为 200、state 是 empty 或 current
curl -s -X POST http://127.0.0.1:28102/mcp \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $OWNER" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"radius_get","arguments":{}}}'
echo

# 6.3 主钥匙的 tools/list 应为 16 个工具
curl -s -X POST http://127.0.0.1:28102/mcp \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $OWNER" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' \
  | python3 -c "import json,sys; print(len(json.load(sys.stdin)['result']['tools']))"
# 应为 16

# 6.4 机的钥匙调一个允许的工具（radius_get），应为 200、无 error
curl -s -X POST http://127.0.0.1:28102/mcp \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $AIKEY" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"radius_get","arguments":{}}}'
echo

# 6.5 机的钥匙的 tools/list 应为 11 个工具
curl -s -X POST http://127.0.0.1:28102/mcp \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $AIKEY" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' \
  | python3 -c "import json,sys; print(len(json.load(sys.stdin)['result']['tools']))"
# 应为 11

# 6.6 机的钥匙调一个拥有者专属的工具（radius_export），应为 200、
#     但 JSON-RPC error code -32003 forbidden，不是 500
curl -s -X POST http://127.0.0.1:28102/mcp \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $AIKEY" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"radius_export","arguments":{}}}'
echo
```

## 7. OAuth 全流程冒烟（用主钥匙 + 临时客户端）

```bash
# 7.1 发起授权（PKCE：先算 challenge；verifier 自己现编一串 43 位以上字符）
VERIFIER='smoke-test-verifier-0123456789abcdefghij'
CHALLENGE=$(printf '%s' "$VERIFIER" | openssl dgst -sha256 -binary | openssl base64 -A | tr '+/' '-_' | tr -d '=')
AUTH_ID=$(curl -s -X POST http://127.0.0.1:28102/oauth/authorize \
  -H 'Content-Type: application/json' \
  -d "{\"client_id\":\"smoke-test\",\"redirect_uri\":\"https://example.invalid/cb\",\"scope\":\"radius:read radius:recall\",\"state\":\"smoke-1\",\"code_challenge\":\"$CHALLENGE\",\"code_challenge_method\":\"S256\"}" \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['authorization_id'])")
echo "auth: $AUTH_ID"

# 7.2 拥有者批准（主钥匙），拿到一次性授权码
CODE=$(curl -s -X POST http://127.0.0.1:28102/oauth/approve \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $OWNER" \
  -d "{\"authorization_id\":\"$AUTH_ID\"}" \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['code'])")

# 7.3 拿授权码 + verifier 换访问令牌（令牌只显示这一次）
TOKEN_JSON=$(curl -s -X POST http://127.0.0.1:28102/oauth/token \
  -H 'Content-Type: application/json' \
  -d "{\"grant_type\":\"authorization_code\",\"code\":\"$CODE\",\"code_verifier\":\"$VERIFIER\",\"client_id\":\"smoke-test\",\"redirect_uri\":\"https://example.invalid/cb\"}")
echo "$TOKEN_JSON" | python3 -c "import json,sys; d=json.load(sys.stdin); print('scope:', d.get('scope'))"
GRANT_TOKEN=$(echo "$TOKEN_JSON" | python3 -c "import json,sys; print(json.load(sys.stdin)['access_token'])")
GRANT_ID=$(echo "$TOKEN_JSON" | python3 -c "import json,sys; print(json.load(sys.stdin)['grant_id'])")

# 7.4 令牌调 radius_get 应为 200、无 error；调 radius_export 应为 -32003
curl -s -X POST http://127.0.0.1:28102/mcp \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $GRANT_TOKEN" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"radius_get","arguments":{}}}'
echo

# 7.5 同一个授权码再换一次，应为 400 invalid_grant（一次性）
curl -s -X POST http://127.0.0.1:28102/oauth/token \
  -H 'Content-Type: application/json' \
  -d "{\"grant_type\":\"authorization_code\",\"code\":\"$CODE\",\"code_verifier\":\"$VERIFIER\",\"client_id\":\"smoke-test\",\"redirect_uri\":\"https://example.invalid/cb\"}"
echo

# 7.6 撤销这次授权，再拿令牌调接口应为 401
curl -s -X POST http://127.0.0.1:28102/oauth/revoke \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $OWNER" \
  -d "{\"grant_id\":\"$GRANT_ID\"}"
echo
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:28102/mcp \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $GRANT_TOKEN" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"radius_get","arguments":{}}}'
# 应为 401

# 7.7 看一眼授权列表（应看到刚才那次授权是 revoked）
curl -s http://127.0.0.1:28102/oauth/grants \
  -H "Authorization: Bearer $OWNER"
echo
```

冒烟用的 `smoke-test` 授权已经在 7.6 撤销了，不用再清。`data/auth.json`
是授权记录文件，第一次走 OAuth 时自动生成，不用手动建。

## 8. 收尾检查

```bash
systemctl status radius-mcp --no-pager | head -5
# active (running)，无报错
ls -la /opt/radius/data/
# 应有 store.json；auth.json 在第一次走 OAuth 后出现
# 生产数据仍为 0 条 Episode、状态 empty、影子期未开始（这次升级不写任何感觉）
python3 -m src.cli status | python3 -c "import json,sys; d=json.load(sys.stdin); print('episodes:', d['episodes'], 'state:', d['current']['state'])"
```

## 回滚

```bash
systemctl stop radius-mcp
cp -a /opt/radius-backup-0.3.0/. /opt/radius/
systemctl start radius-mcp
systemctl is-active radius-mcp
curl -s http://127.0.0.1:28102/health
```

回滚后 `/etc/radius.env` 里多出来的 `RADIUS_AI_TOKEN` 那一行可以留
着（0.3.0 的代码不读它），也可以删掉；删之前确认没有客户端在用它。
