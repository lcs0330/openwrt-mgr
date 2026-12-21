# OpenWrt 管理器（飞牛 fnOS 应用 · FPK）

在飞牛 NAS 上集中管理局域网内的 OpenWrt 路由器。**Docker 应用形态**，通信采用 **ubus HTTP gateway 优先 + 老 LuCI RPC 自动回落** 双栈（Web 终端走 SSH），host 网络保证局域网可达。兼容最新 OpenWrt 25.12 及老版本。

## 功能

| 功能 | 实现 |
|---|---|
| 局域网自动发现 | TCP 探测 + ubus/RPC 指纹识别，支持自定义 CIDR 网段 |
| 设备增删改查 | SQLite 持久化，密码 Fernet 加密存储，API 不返回密文 |
| 状态监控 | 型号/固件/uptime/负载/内存、接口流量、DHCP 租约 |
| 快捷操作 | 重启、重启网络、WiFi 开关（ubus 优先，SSH 兜底） |
| 批量管理 | 多选设备批量执行操作 |
| Web SSH 终端 | WebSocket + paramiko，浏览器内交互式 shell |
| 配置备份恢复 | 通过 ubus `file.read/write`（回落 `fs.readfile/writefile`）导出/恢复 UCI 配置 |

## 通信协议（重要）

OpenWrt 官方已弃用老的 `/cgi-bin/luci/rpc/*`（JSON-RPC 1.0，需额外装 `luci-mod-rpc`，且已无人维护）。本应用默认使用官方推荐的 **ubus HTTP gateway**：

- **现代路径**（OpenWrt 22.03+ / 25.12，`/ubus`，JSON-RPC 2.0）：
  `session.login` 拿 `ubus_rpc_session` → 调用 `system.info/board`、`uci.get/set/commit`、`file.read/write` 等对象。
- **兼容路径**（老版本，需装 `luci-mod-rpc`）：自动回落到 `/cgi-bin/luci/rpc/*`。
- 探测结果按设备缓存，某后端调用失败时自动切换到另一后端。
- 操作类另有 SSH 命令兜底。

## 目录结构

```
openwrt-mgr/
├── manifest                    # 应用清单（INI）
├── ICON.PNG / ICON_256.PNG     # 图标 64 / 256
├── config/
│   ├── privilege               # 运行权限（package 用户）
│   └── resource                # docker-project 资源声明
├── cmd/                        # 生命周期脚本（start/stop/status + 安装升级卸载配置钩子）
├── wizard/                     # 安装/升级/卸载/配置向导
├── app/
│   ├── docker/docker-compose.yaml   # host 网络 + 数据卷 + 端口 18080
│   └── ui/config                    # 桌面入口（iframe 指向 18080）
├── src/                        # 应用源码
│   ├── app.py                  # FastAPI 入口
│   ├── core/                   # 配置/加密/数据库/LuCI/发现/SSH
│   ├── api/                    # 设备/监控/操作/备份/终端路由
│   ├── static/                 # 前端控制台
│   └── requirements.txt
├── scripts/
│   ├── gen-icons.py            # 纯标准库图标生成
│   ├── sync-version.py         # 版本号对齐
│   └── build-fpk.sh            # 本地打包
└── .github/workflows/release.yml    # 多架构镜像 + FPK 自动发布
```

## 构建与发布

### 方式一：GitHub Actions 全托管（推荐）

1. Fork 本仓库到你的 GitHub 账号。
2. 镜像地址已预置为 `ghcr.io/lcs0330/openwrt-mgr:1.1.1`。仓库名需与 GitHub 实际仓库一致（当前按 `openwrt-mgr` 命名，CI 用 `${{ github.repository }}` 自动取，无需手改）。
3. 打 tag 触发流水线：
   ```bash
   git tag v1.1.1 && git push origin v1.1.1
   ```
4. 流水线自动完成：
   - buildx 构建 `linux/amd64` + `linux/arm64` 镜像推送到 GHCR
   - fnpack 1.2.1（免签名）打包 `.fpk`
   - 上传 `.fpk` 到 GitHub Releases

### 方式二：本地打包

先自行构建并推送多架构镜像，再打包：

```bash
# 1) 构建并推送镜像（需 docker buildx）
docker buildx build --platform linux/amd64,linux/arm64 \
  -t ghcr.io/lcs0330/openwrt-mgr:1.1.1 --push .

# 2) 修改 compose 镜像地址后打包
FNPACK_BIN=/path/to/fnpack-1.2.1-linux-amd64 ./scripts/build-fpk.sh 1.0.0
```

> **签名说明**：fnpack 1.3.x 默认强制开发者证书签名；1.2.x 不签名。手动安装场景使用 1.2.x 即可。上架应用中心才需要开发者证书。

## 安装到飞牛

1. 在飞牛「应用中心」选择手动安装，上传 `.fpk`。
2. 安装后从桌面打开「OpenWrt 管理器」（默认端口 18080）。
3. 点击「扫描局域网」发现路由器，或手动添加设备并填写 LuCI 账号密码。
4. Web 终端功能需路由器开启 SSH（OpenWrt 默认开启）。

## 本地开发

```bash
cd src
pip install -r requirements.txt
APP_DATA_DIR=/tmp/openwrt-mgr python -m uvicorn app:app --host 0.0.0.0 --port 18080
```

访问 `http://localhost:18080`。

## 安全说明

- 凭据以 Fernet 加密保存在 `TRIM_PKGVAR/data/.secret.key`（权限 0600），升级不丢。
- API 只返回 `has_password` 布尔值，不返回密文。
- 桌面入口设置 `allUsers: false`，仅管理员可见。
- 应用使用 host 网络，端口 18080 会在 NAS 局域网暴露；请仅在可信网络使用，或用防火墙限制访问来源。

## 已知限制

- 未在真实飞牛设备上验证（当前环境无法运行 fnpack 与安装测试），需在设备上实测。
- ubus 各对象方法签名可用路由器上 `ubus -v list` 查看；不同版本略有差异，双栈 + SSH 兜底已覆盖常见情况。
- `/ubus` 端点由 `uhttpd-mod-ubus` 提供（LuCI 默认自带）；若路由器精简掉 LuCI，需保证该组件存在或依赖 SSH。
- 恢复配置后需重启路由器生效。
