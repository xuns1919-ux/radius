# examples — 最小可跑示例

先在自己的服务器上跑起 Radius（见主 README 的“别人怎么用”），再用下面这些：

- `mcp-config.json`：MCP 客户端配置片段。Cherry Studio 在 MCP 设置里新增 HTTP 类型服务器，照着填；Claude Code 把它放进项目 `.mcp.json` 的 `mcpServers`。`<你的 RADIUS_API_TOKEN>` 换成自己的 token，不要把真 token 提交进仓库。
- `curl-get.sh`：读当前感觉。`sh examples/curl-get.sh`
- `curl-commit.sh`：写一条此刻的感觉。`sh examples/curl-commit.sh`

两个脚本都读环境变量 `RADIUS_API_TOKEN`（必填）和 `RADIUS_MCP_URL`（默认 `http://127.0.0.1:28102/mcp`，远程部署时改成自己的地址）。
