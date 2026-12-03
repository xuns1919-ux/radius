# 网页前端怎么部署

Radius 的网页前端只有一个静态文件：`frontend/index.html`。它自己没有后端，
打开之后在页面里填实例地址和钥匙，现调你服务器上的 MCP 接口。数据只来自
你填的那个实例，页面里没有任何示例数据。

## 先选一条路

部署之前先选一种走法，两种都可以，页面是同一个文件：

|  | 走公网 | 走内网 |
| --- | --- | --- |
| 样子 | 像 Ombre Brain 那样：自己的域名，`https://` 打开 | 只在自己的内网里打开，没有公网地址 |
| 需要什么 | 一个自己的域名、一条公网 DNS 解析、一个证书 | 一台已经在内网里的服务器（比如 Tailscale），设备连进同一个内网 |
| 打开地址 | `https://你的域名` | `http://内网地址` |
| 谁能打开 | 任何能上网的人都能打开这个页面（页面本身还要贴钥匙才能进） | 只有连进这个内网的设备才能打开，公网打不开 |
| 证书 | Let's Encrypt 免费证书 | 不用证书，内网流量本身已经加密 |

选好了就看对应的那一节。两条路在页面里填的东西是一样的，
区别只在地址和证书。

## A. 走公网

### A1. 把文件放到服务器上

```bash
# 在仓库目录里
scp -r frontend your-server:/var/www/radius
```

服务器上只需要这一个目录，里面只有一个 `index.html`。

### A2. nginx 配一个域名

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

### A3. 拿证书

```bash
certbot --nginx -d radius.example
nginx -t && systemctl reload nginx
```

证书下来之前，域名要先解析到这台服务器，不然证书拿不到。
证书下来之后，打开 `https://radius.example`，应该直接看到开头动画，
然后是登录卡。

### A4. 检查一下

- 打开 `https://radius.example`：看到登录卡，说明静态文件供出来了。
- 贴上主钥匙，实例地址填好，点验证：通过就进“此刻”，自动重读一次。
- 贴错了会明说 Token 不对；地址不对或服务没应答也会明说，不会卡在转圈。

## B. 走内网

内网的意思是：页面只在你自己的内网里能打开，公网打不开，
也不用买域名、不用解析、不用证书。下面以 Tailscale 为例，
别的内网（WireGuard、家里的局域网）道理一样。

### B1. 把文件放到服务器上

和公网一样：

```bash
# 在仓库目录里
scp -r frontend your-server:/var/www/radius
```

### B2. 找到服务器的内网地址

在服务器上看：

```bash
tailscale ip -4
tailscale status
```

`tailscale ip -4` 给出服务器的内网 IP（一般是 `100.64.0.0/10` 里
的一个地址，比如 `100.64.0.10`）；`tailscale status` 里能看到
服务器在内网里的名字，形如 `your-server.tailnet-name.ts.net`，
内网里直接用这个名字就能解析到它。

### B3. nginx 只绑内网地址

关键就一点：`listen` 只写内网 IP，不要写 `0.0.0.0`，
这样页面就只在内网里能打开，公网连不上。下面是一个能直接用的样子，
把内网 IP 和内网名字换成你自己的：

```nginx
server {
    listen 100.64.0.10:80;
    server_name your-server.tailnet-name.ts.net;
    root /var/www/radius;
    index index.html;
}
```

然后检查并重载：

```bash
nginx -t && systemctl reload nginx
```

### B4. 证书：内网一般不用

内网流量本身已经加密（Tailscale 走的是 WireGuard），
所以页面用 `http://` 打开就行，不用配证书。

如果想在内网里也用 `https://`，可以试试 `tailscale cert`，
给内网名字拿一个证书。但不是每个账号都支持，
不支持时会直接报错，那就用 `http://`，不用硬上。

### B5. MCP 接口也可以走内网

如果你的 MCP 本来只在内网里（没有公网地址），
可以在同一个 nginx 里再加一段，把它也挂到内网地址上，
页面填内网地址就能调：

```nginx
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
```

如果你的 MCP 已经有公网地址，页面直接填那个公网地址就行，
不用再配这一段。

### B6. 检查一下

- 先确认要打开页面的设备已经连进同一个内网（手机上也要装内网客户端并登录）。
- 在内网里打开 `http://your-server.tailnet-name.ts.net`：看到登录卡，
  说明静态文件供出来了。
- 从公网打开同一个地址应该打不开：这正是内网的意思。
- 贴上主钥匙，实例地址填好，点验证：通过就进“此刻”。

## 页面里填什么（两条路都一样）

- **实例地址**：填你 MCP 的地址。走公网就填公网地址，
  例如 `https://radius.example/radius-mcp`；
  走内网就填内网地址，例如 `http://your-server.tailnet-name.ts.net/radius-mcp`。
  填完之前，页面顶部会一直提醒你还没填地址。
- **主钥匙**：登录卡和钥匙页里贴 `RADIUS_API_TOKEN`，只存这个浏览器，
  下次打开不用再贴。换浏览器或点了“退出”要重新贴。
- **机的钥匙**：钥匙页里另外一格贴 `RADIUS_AI_TOKEN`，和主钥匙分开放。
  机调接口走这把钥匙，只能调对话用的 11 个工具。

## 跨域

浏览器里的页面调 MCP 是跨域请求，MCP 那边要放行。只对 `/radius-mcp`
开跨域就够了：预检返回 `Access-Control-Allow-Origin *`，允许
`POST` / `OPTIONS`，允许 `Content-Type` 和 `Authorization` 头。
不要把 MCP 服务本身绑到 `0.0.0.0` 对外暴露，永远走 nginx 这一层。

## 其他

- 打开实例地址本身（比如直接在浏览器里访问 `/radius-mcp`）返回 404
  是正常的：它只认 POST。

---

本文件是通用做法，里面的域名、路径、内网地址、钥匙名都是占位写法，
按自己的实际情况换。真实的域名、IP、钥匙值不要写进任何公开文档。
