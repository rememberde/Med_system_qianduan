# 临时经 A5000 访问 P40

当前本机到 P40 的路径是：Windows SSH SOCKS `127.0.0.1:1081` → `a5000-102` → `xjm@172.27.111.135`。本地 Flask 容器通过 `host.docker.internal:1081` 使用这个代理；只监听本机回环地址。P40 上的服务配置没有改动。

在本项目目录运行：

```powershell
./scripts/p40-ssh-tunnel.ps1 status
./scripts/p40-ssh-tunnel.ps1 start
./scripts/p40-ssh-tunnel.ps1 stop
```

如果重启 Windows 或 SSH 连接中断，运行 `start` 重新建立通道。运行中的 Flask 容器已从 `.env` 读取 `CAMPUS_SOCKS_PROXY_URL=socks5h://host.docker.internal:1081`，隧道重建后无需重启容器。

恢复原 VPN 路径时，先将 `.env` 的 `CAMPUS_SOCKS_PROXY_URL` 改回 `socks5://easyconnect_cell:1080`（或删掉该行），运行 `docker compose up -d --no-deps flask-app`，再运行 `./scripts/p40-ssh-tunnel.ps1 stop`。

已核验：本地 `http://127.0.0.1:8081/api/health`、切片元数据、实际 JPEG 瓦片和 P40 分割服务 `/health` 均可访问。P40 的 5203、5204 端口当前没有服务监听，与隧道无关；区域生成、旧版 DoNet 接口暂不可用。
