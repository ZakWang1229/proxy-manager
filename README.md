# proxy-manager

管理本机 sing-box 的订阅节点和端口。所有入口只监听 127.0.0.1，支持 HTTP 和 SOCKS5。应用自行指定端口。没有 TUN、系统代理、进程或域名分流。

| 端口 | 订阅 | 选择方式 |
| --- | --- | --- |
| 7890 | AI | 手动 |
| 7891 | 魔戒 | 自动测速 |
| 7892 | 魔戒 | 手动 |
| 7899 | 直连 | DIRECT |

```powershell
proxy-manager status
proxy-manager nodes --port 7892
proxy-manager select --port 7892 --name "香港-优化2"
proxy-manager check
proxy-manager test
proxy-manager test --port 7890
proxy-manager update
curl.exe -x http://127.0.0.1:7892 https://example.com
```

编辑 config/ports.yaml 定义端口。订阅来自用户目录下的 .secrets/proxy_manager/providers.yaml，默认节点位于同目录 defaults.json。控制接口使用 controller.key 和本地端口 19091。不要提交订阅、生成配置或密钥。

check 先并发测试运行中的端口，再拉取并校验完整订阅配置。退出码仍反映配置校验结果。test 只测端口，任一失败返回 1。两者都可用 --port 或 --group 限定测速范围。延迟为通过本地 HTTP 代理建立隧道、完成 TLS 握手并收到 Google generate_204 响应头的总时间，预期 HTTP 204。每次套接字操作超时为 6 秒。

update 和 reload 均手动刷新全部订阅，配置变化时重启服务，会中断现有连接。新监听启动失败时尝试回滚。自动测速不更新订阅。status 显示节点选择，实际连通性需用目标应用验证。

check 使用 %LOCALAPPDATA%\ProxyManagerBox\sing-box.exe 在用户临时目录校验，无需管理员权限。升级服务内核时同步更新此副本。


Windows 服务 ProxyManagerBox 由 WinSW 开机启动。授权后所有命令均可由普通用户执行。配置变化时先备份到用户的 .secrets/proxy_manager/previous.json，再原地写入 config.json。已停止的服务保持停止。写入途中断电时可能需要从备份恢复。

首次安装或重装后，在项目目录的管理员 PowerShell 中运行一次以下命令。使用日常运行 proxy-manager 的用户 SID，附加 -Revoke 可撤销授权。

```powershell
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
.\windows\access.ps1 -AccountSid $sid
```

授权只增加该用户对 ProxyManagerBox 的启停权限和对 data\config.json 的读写权限。该用户下运行的程序也可以读取节点配置、变更代理和中断服务。服务程序与启动脚本没有开放写权限。旧版 apply.ps1 不再使用。

## Linux

运行 python3 proxy_manager.py，依赖 PyYAML。用户目录下 .secrets/proxy_manager/ 存放 ports.yaml、providers.yaml、defaults.json、controller.key、dns.txt（DNS 服务器地址）及生成的 config.json。首次运行 update 生成配置。内核位于 ~/.local/bin/sing-box。安装系统服务时，将 proxy-manager@.service 中的 %i 替换为运行用户的用户名，按实际主目录调整路径，保存为 /etc/systemd/system/proxy-manager.service。
示例配置使用 2880（AI 节点快照）和 2889（直连）。节点快照不会自动拉取订阅。控制端口为本机 19091。
