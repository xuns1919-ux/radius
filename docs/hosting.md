# 网页前端怎么挂到自己的域名上

Radius 的网页前端只有一个静态文件：`frontend/index.html`。它自己没有后端，
打开之后在页面里填实例地址和钥匙，现调你服务器上的 MCP 接口。数据只来自
你填的那个实例，页面里没有任何示例数据。

做法和 Ombre Brain 那套一样：nginx 挂在自己的域名上，443 加证书，
静态文件直接由 nginx 供出来。

## 1. 把文件放到服务器上

```bash
# 在仓库目录里
scp -r frontend your-server:/var/www/radius
```

服务器上只需要这一个目录，里面只有一个 `index.html`。

## 2. nginx 配一个域名

下面是一个能直接用的样子，把 `radius.example` 换成你自己的域名，
把 `/var/www/radius` 换成你实际放文件的目录：

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name radius.example;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name radius.example;

    ssl_certificate /etc/letsencrypt/live/radius.example/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/radius.example/privkey.pem;

    root /var/www/radius;
    index index.html;

    location / {
        try_files $uri $uri/ =404;
    }

    # MCP 接口和前端走同一个域名：浏览器里的页面直接调它
    location = /radius-mcp {
        add_header Access-Control-Allow-Origin * always;
        add_header Access-Control-Allow-Methods "POST, OPTIONS" always;
        add_header Access-Control-Allow-Headers "Content-Type, Authorization" always;
        if ($request_method = OPTIONS) {
            add_header Access-Control-Allow-Origin * always;
            add_header Access-Control-Allow-Methods "POST, OPTIONS" always;
            add_header Access-Control-Allow-Headers "Content-Type, Authorization" always;
            return 204;
        }
        proxy_pass http://127.0.0.1:28102/mcp;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 120s;
    }
}
```

只供静态文件，MCP 接口走同一个域名上的 `/radius-mcp`（上面那块配置里
已经带上了），前端在浏览器里直接调它，不用再配第二个域名。

## 3. 拿证书

```bash
certbot --nginx -d radius.example
nginx -t && systemctl reload nginx
```

证书下来之后，打开 `https://radius.example`，应该直接看到开头动画，
然后是登录卡。

## 4. 在页面里连上自己的实例

- **实例地址**：填你 MCP 的公网地址，例如 `https://radius.example/radius-mcp`。
  填完之前，页面顶部会一直提醒你还没填地址。
- **主钥匙**：登录卡和钥匙页里贴 `RADIUS_API_TOKEN`，只存这个浏览器，
  下次打开不用再贴。换浏览器或点了“退出”要重新贴。
- **机的钥匙**：钥匙页里另外一格贴 `RADIUS_AI_TOKEN`，和主钥匙分开放。
  机调接口走这把钥匙，只能调对话用的 11 个工具。

## 5. 跨域

浏览器里的页面调 MCP 是跨域请求，MCP 那边要放行。只对 `/radius-mcp`
开跨域就够了：预检返回 `Access-Control-Allow-Origin *`，允许
`POST` / `OPTIONS`，允许 `Content-Type` 和 `Authorization` 头。
不要把 MCP 服务本身绑到 `0.0.0.0` 对外暴露，永远走 nginx 这一层。

## 6. 检查一下

- 打开 `https://radius.example`：看到登录卡，说明静态文件供出来了。
- 贴上主钥匙，实例地址填好，点验证：通过就进“此刻”，自动重读一次。
- 贴错了会明说 Token 不对；地址不对或服务没应答也会明说，不会卡在转圈。
- 打开实例地址本身（比如直接在浏览器里访问 `/radius-mcp`）返回 404
  是正常的：它只认 POST。

---

本文件是通用做法，里面的域名、路径、钥匙名都是占位写法，
按自己的实际情况换。真实的域名、IP、钥匙值不要写进任何公开文档。
