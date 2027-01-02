# ECHGUARD
仓库：https://github.com/EdgarJOJOP/ECHGUARD
双栈并行查询全链路加密dns机制，拥有53端口一样的速度，自动从多个上游 DNS 中选择最快响应结果。用户可自由自定义加密 DNS 与 Bootstrap DNS（禁用 53 端口以提升安全性）。内置可配置 TTL 与大小限制的 DNS 缓存，支持识别并应用 AdGuard Home 拦截规则实现域名过滤。采用异步方式记录 DNS 请求日志，到达阈值自动裁剪日志，内存达到设定阈值后自动转存至本地文件并清理内存。整体代码已对内存占用和 CPU 使用进行了深度优化,比隔壁AdGuard Home不会内存回收的强很多(配置默认情况本软件在软件运行半个小时内会自动整理内存从300+MB直接降低70-80百分之，理论需要的内存为70-100MB)。

# 加密dns与ECH同属于网络加密的最后一块拼图，类似只输入223.6.6.6的都输入明文dns，完全能对任何设备进行流量劫持(默认被流量劫持)，所以必须使用加密dns并且放弃类似223.6.6.6的明文传输。

# 推荐开源的拦截规则项目：
    - https://github.com/hululu1068/AdGuard-Rule
    - https://github.com/sjhgvr/oisd
    - https://github.com/hagezi/dns-blocklists

# 新功能：

新增自动提权为管理员和root，如果不给，可能只影响arp防护功能。

**注意：** 服务器部署记得在配置文件中记得关闭arp_protection和ndp_protection(云服务器路由的arp表和ndp表有防火墙不支持密集毫秒ping)。

## 1.默认开启根服务器进行迭代解析域名真实ip（根→TLD→权威 + DNSSEC 严格验证）：

优点：首次访问网站域名和所需的其它域名后使用缓存+主动预刷新缓存，获取速度非常快(3-20ms)，拥有全供应链验证验证防止中间人进行投毒，优先使用ipv6北京主根服务器和其它地域根服务器进行获取，响应快的同时安全也完整保证全访问链可能出现的供应链投毒问题。

缺点：很多远程部署的加密dns获取的APP的ip无法正常浏览APP，只能使用加密dns上游作为域名解析才能让APP正常浏览

下方配置文件中的配置片段就是控制使用中国境内(包括台湾等)根服务器的配置项里面已经完整集成和说明使用方式和配置参数含义，开启状态下默认进行DNSSEC 供应链严格验证，其中在根服务器网址(root-servers.net)中可以完整使用优先最近任播ip地址的dns解析，也就是使用ipv4和ipv6的根ip会被自动引导到中国境内最近的服务器上，也就是内网响应级别(3-20ms)，然后进行迭代解析出域名真实ip。


配置文件config.yaml:
```iterative:
      enabled: true            # 默认关闭，设为 true 开启迭代解析
      # 根服务器列表（默认 IANA 13 根，留空或省略则使用内置列表）
      # 可自定义覆盖：- "198.41.0.4"
      root_servers: ["2001:7fd::1","2001:500:2f::f","193.0.14.129","192.5.5.241"]
      # 单跳查询超时（毫秒）
      timeout_ms: 2000
      # 迭代最大深度（根→TLD→权威的跳数上限）
      max_depth: 8
      # 严格 DNSSEC：链验证失败（bogus）时丢弃响应返回 SERVFAIL
      strict_dnssec: true
      # 全局确认：迭代结果与加密上游结果做一致性交叉验证，不一致返回 SERVFAIL
      cross_verify: true
```

## 2.支持ipv4的arp防护避免流量劫持的高危风险(ipv6是NDP防护)：

win安装npcap （https://npcap.com/#download ），linux不管有root就行。

win记得安装360杀毒(https://sd.360.cn/ )比360安全管家管用。

支持的arp防御：

    攻击类型	攻击包特征
    1	网关冒充	Sender IP=网关IP, Sender MAC=攻击者MAC
    2	IP 冲突	Sender IP=本机IP, Sender MAC=攻击者MAC
    3	GARP 宣告（最危险）	Opcode=2, Sender IP=Target IP=网关, MAC=攻击者
    4	双向 MITM	同时发包 Sender=网关(攻MAC) 和 Sender=本机(攻MAC)
    5	ARP 应答投毒	Opcode=2, Sender IP=网关, MAC=攻击者 → Target=本机
    6	目标端伪装	Target=网关IP, Target MAC≠正确MAC 回应者攻击
    7	基线污染（启动时）	程序刚启动时第一个收到的 ARP 包被设为基线
    8	Opcode=2 回复劫持	正常请求 谁有网关IP? 后被攻击者抢先用错误 MAC 回复
    9	ARP Flood/风暴	短时间内大量不同 MAC 声称是网关/本机

## 3.支持ipv6的NDP防护避免流量劫持的高危风险：

这个功能默认不开启。

支持的NDP防御：

    攻击类型           说明
    4.1.1	NS/NA 欺骗	  常驻嗅探基线 + 主动 NS 探测
    4.1.2	NUD 失败	  _nud_tracker 80ms 窗口追踪
    4.1.3	DAD DoS	sniff   检测 ≥3 次 DAD NS
    4.2.1	恶意路由器 (Rogue RA)  	  检测未知 MAC 源发 RA
    4.2.2	默认路由器被"杀死"	  NUD 失败可感知，无主动切换
    4.2.3	合法路由器变坏	  硬件 MAC 不变时无法检测（需 SEND）
    4.2.4	伪造 Redirect	  sniff 非网关源 Redirect
    4.2.5	虚假 on-link 前缀	  RA 携带假前缀——检测到未知 RA 源可覆盖
    4.2.6	虚假地址配置前缀	  同上，本质是 RA 子类
    4.2.7	参数欺骗 (hop limit / M/O 标志)	  未检查——RA 中 CurHopLimit、M/O 标志未校验
    4.3.1	Replay 攻击	  静态 NDP 终局防御
    4.3.2	远程 NDP DoS	  T7 邻居表增长率监控


## 4.支持config.yaml自定义根目录证书集验证上游加密dns是否可靠：

      根目录证书集下载链接: https://curl.se/ca/cacert.pem
      
      (如果不放心本机的ca有没有被替换，就删除本机全部证书后下载上面的根目录证书集，导入进去就行(问ai命令)。
        就算删除完本机的全部ca证书，该程序也能正常运行。
      )

      这是 Mozilla 维护的 CA 证书包，由 curl 项目打包提供，不依赖 Windows和linux系统存储。
      
      config.yaml：
      
      `tls:
            ca_path: "D:/dns/certs/cacert.pem"  # 只信任此 CA，系统 CA 被完全禁用
      `
      自己只设置自己搭建的上游服务器就只导入你公共 CA签发的(阿里云/腾讯云/华为云)的证书(不要密钥).

      证书扎订(Certificate Pinning)也是一样，程序将只信任这张证书，连 CA 都不需要信任:
      
      示例：
      
      `openssl s_client -connect dns.alidns.com:443 -servername dns.alidns.com </dev/null | openssl x509 -outform PEM > alidns-cert.pem`
      
## 5.config.yaml支持与划分vlan或vxlan的上层交换机或路由进行通信和修复：

    设置在config.yaml下的arp_protection和ndp_protection配置项中，不支持自动嗅探vlan和vxlan(当然运行软件的机子上设置了vlan或vxlan后再配置文件中设置vlan或vxlan，是让软件与上层交换机或路由进行正常通信或存在的内网通信问题会自动修复)。
 
# 1. 安装库

使用python3.13+版本，无论是python官方版(https://www.python.org/downloads/release/python-3132/ )还是conda版(https://repo.anaconda.com/miniconda/Miniconda3-latest-Windows-x86_64.exe )。

`pip install -r requirements.txt`

# 2. 本地 DoH / DoT / DoQ 服务证书（自动生成、自动信任、自动续期）

程序启动时会自动检查并生成程序目录下的 `certs/localhost.crt` 和 `certs/localhost.key`（源码运行时是项目根目录；Windows 是 `ECHGUARD.exe` 所在目录；Linux 安装后是 `/opt/echguard`）。生成参数与 `证书创建命令.txt` 一致：EC secp384r1、SHA-384、365 天、CN=localhost；SAN 始终包含 `localhost`、`127.0.0.1`、`::1`，还会自动收集 `server.doh` / `server.dot` / `server.doq` 的 `host`、`ipv6.host` 与 DoT/DoQ 的 `domain` 中的域名或具体 IP（`0.0.0.0` / `::` 通配地址不加入 SAN）。程序不依赖 openssl 命令行，证书也不会随可执行文件打包。实现使用 pyOpenSSL 校验已有证书，使用其底层 cryptography 构建证书。

`host` 可以写 IP，也可以写域名（例如 hosts 同时把 `dns.y57.top` 映射到 `127.0.0.1` 与 `::1`）。写域名时，IPv4 监听使用其 A 记录、IPv6 监听使用其 AAAA 记录（并与 `ipv6.host` 去重，不会重复绑定 `::1`），两个地址族都使用这个域名；域名同时进入证书 SAN，`Alt-Svc` 也会为 IPv4 与 IPv6 分别记录 HTTP/3 端口。旧版本中“域名只在 IPv4 生效 / IPv6 仍用 ::1 / 证书只有 localhost”的问题在这个版本已修复。DoT/DoQ 的 `domain` 也会真正进入证书 SAN，而不是只打印日志。

已有有效证书会复用；证书缺失、损坏、过期、距到期不足 **30 天**、证书与私钥不匹配或 SAN 缺少配置要求的名称时会自动重建（先写临时文件再原子替换）。程序运行中每 6 小时复查一次，续期后会自动重启本地加密 DNS 监听以加载新证书。证书不会进入发布包。

**自动导入受信任根存储并清理旧证书：**

* Windows：管理员（程序默认自动请求 UAC 提权）写入“计算机”的 Root 存储并清理计算机/当前用户 Root 里的旧 ECHGUARD 自签证书；非管理员运行则写入“当前用户”的 Root 存储。使用系统 crypt32 API，不调用 PowerShell。若旧证书只存在于计算机 Root，普通权限进程无法删除，会记录为“待管理员清理”，下次管理员启动时删除。
* Linux：需要 root，并支持 Debian/Ubuntu（`/usr/local/share/ca-certificates` + `update-ca-certificates`）、RHEL/Fedora（`/etc/pki/ca-trust/source/anchors` + `update-ca-trust extract`）、Arch（`/etc/ca-certificates/trust-source/anchors` + `trust extract-compat`）、SUSE（`/etc/pki/trust/anchors` + `update-ca-certificates`）。锚点文件名为 `echguard-<SHA1>.crt`，只清理该前缀的旧 ECHGUARD 锚点。
* 只自动导入 ECHGUARD 自己生成的证书（新证书 Subject 带 `O=ECHGUARD` / `OU=Local TLS Autogenerated`；旧版 1.0.1 形状的 localhost 证书也能识别）。通过 `cert_path` 使用的公共 CA/企业证书/自备证书不会被自动加入根存储。
* 也可在客户端显式使用 `--cacert /opt/echguard/certs/localhost.crt`（Linux 或 curl）或 Windows `curl.exe --cacert ...`，不依赖系统信任库。

# 3. 开启全链路加密最后一块拼图ECH(可选)

目前cloudflare的加密dns都支持ech，查询网站或加密dns是否支持ech扩展网站(https://doh-ech-check.foreverlink.love/ ),也可以自行搭建加密dns反代nginx或者caddy开启ech就能正常使用ech加密。
使用和写法全部在config.yaml文件里，默认是关闭的。

# 4. 运行与打包

默认关闭本地53端口服务器。

`python main.py`

打包后的初始运行目录只有三项：`echguard`（Windows 为 `ECHGUARD.exe`）、`config.yaml`、`logs`。首次启动（或证书缺失时）会在同目录自动生成 `certs/` 文件夹，其中是 `localhost.crt`、`localhost.key`。过滤规则、图标以及所有 Python 依赖在可执行文件内部；`logs` 会在首次运行时自动生成。`config.yaml` 必须和可执行文件放在同一目录，程序不会自动生成配置文件。

仓库不包含 `logs`、`certs`、`rules`、`__pycache__` 等运行或缓存目录；Windows/Linux 单文件包不打包 `certs`，规则和图标打进可执行文件。源码方式运行不再要求手动准备证书，首次启动会在项目根目录自动生成 `certs/`；`rules/` 是可选的，存在时打包，不存在时跳过，程序仍按 `config.yaml` 的 `rules_urls` 下载远程规则。

Windows 打包后带系统托盘：控制台窗口最小化后自动隐藏到托盘；右键托盘图标可选“打开窗口”“开机自启动”（勾选/取消，写入当前用户 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，值名 `ECHGUARD`，命令为当前运行的程序）和“退出”。托盘启动失败不会影响 DNS 服务；设置环境变量 `ECHGUARD_DISABLE_TRAY=1` 可禁用托盘。

## 4.1 可选内存加固：mimalloc secure

ECHGUARD 默认使用打包时所用 CPython 解释器内嵌的分配器。`PYTHONMALLOC=mimalloc` 只能选择 CPython 已经编译好的 mimalloc，**不等于 mimalloc secure**；secure 是编译 mimalloc 时的 `MI_SECURE` 选项，不能在 `main.py`、`PYTHONMALLOC` 或 Nuitka 打包参数中临时打开。CPython 3.13 捆绑的 mimalloc 默认 `MI_SECURE=0`；在 Windows x64、Anaconda Python 3.13.17 上设置 `PYTHONMALLOC=mimalloc` 并用 `MIMALLOC_VERBOSE=1` 检查时，实际输出为 `mimalloc: secure level: 0`。

如果优先考虑堆加固而不是吞吐，可自行重建一个启用 secure 的 CPython 3.13+，再让 Nuitka 使用这个解释器：

1. 获取与目标版本一致的 CPython 3.13 源码，并按官方文档准备原生工具链：Windows 用 MSVC Build Tools；Debian/Ubuntu 用 gcc 等。
2. 编译 CPython 时定义 `MI_SECURE=4`（CPython 3.13 自带的 mimalloc 2.1.2 中，上游的 `MI_SECURE=ON` 对应 level 4）：
   - Linux：在 CPython 源码目录中把该定义加入 CFLAGS 后，执行该版本正常的 `./configure --with-mimalloc`、`make`、`make install`，例如先执行 `export CFLAGS="-DMI_SECURE=4 ${CFLAGS:-}"`。
   - Windows：在 CPython 的 `PCbuild\pythoncore.vcxproj` 中，为编译 `Objects\obmalloc.c` 的 `pythoncore` 工程加入预处理器定义 `MI_SECURE=4`，再按 CPython 文档用 MSVC 构建 Release。
   - 这些编译选项必须作用在 **CPython 本体** 上。Nuitka 的 `--zig` 只编译 Nuitka 生成的 C 代码，不会重新编译 `python313.dll` 里的 mimalloc。
3. 确认使用的是新解释器（示例需在不会自动提权、且接受环境变量的普通终端里执行）：
   ```bat
   set "PYTHONMALLOC=mimalloc"
   set "MIMALLOC_VERBOSE=1"
   C:\python-secure\python.exe -c "print('ok')"
   ```
   ```bash
   PYTHONMALLOC=mimalloc MIMALLOC_VERBOSE=1 /opt/python-secure/bin/python3 -c "print('ok')"
   ```
   标准错误输出中应看到 `mimalloc: secure level: 4`。只看到 `PYTHONMALLOC=mimalloc` 或启动日志中的 `mimalloc` 不足以确认 secure 生效；Windows 官方安装包和本机 Anaconda 预编译 Python 默认不是 secure。
4. 用这个 secure 解释器安装 `requirements.txt` 和 Nuitka，然后按 4.3 / 4.4 节打包，并确保打包解释器仍是它：
   - Windows：在运行 `packaging\windows\build_win.bat` 前设置 `set "PY=C:\python-secure\python.exe"`。
   - Linux：先删除旧的 `.build-venv`，再设置 `PYTHON=/opt/python-secure/bin/python3` 运行 `bash packaging/linux/build_linux.sh`（脚本会用 `PYTHON` 创建 `.build-venv`）。
5. 在测试机以普通（非管理员）终端设置 `MIMALLOC_VERBOSE=1` 和 `ECHGUARD_NO_ELEVATE=1` 启动一次发布包，确认标准错误仍显示 `mimalloc: secure level: 4`，验证后移除这两个环境变量。仅检查构建机环境变量不等于验证了发布包。

注意：mimalloc secure 是分配器层面的加固，能增加堆溢出、重复释放等利用难度，但不能让所有 Python、C、C++ 和第三方库的代码达到 Rust 的安全保证，也不保证内存漏洞消失。2026-12-22 本机同一 CPython 3.13.17 的受控缓存基准中，`MI_SECURE=4` 相比同构建的默认 mimalloc，命中吞吐中位数下降约 12.54%，丢弃 Message 后的 RSS 上升约 6.63%；是否值得开启由部署方按安全需求决定。本仓库默认不开启，也不随发布包附带 secure 版 Python。

## 4.2 安装 Nuitka

Windows（Python 3.13 上 Nuitka 不再允许 `--mingw64`，下面使用 `--zig`；也可安装 MSVC Build Tools 后改用 `--msvc=latest`）：

```bat
python -m pip install "nuitka[onefile]" ziglang pystray Pillow pyOpenSSL
```

Linux（在 Debian / Ubuntu 上打包，不能在 Windows 上交叉编译 Linux 二进制）：

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip build-essential patchelf dpkg-dev
```

Nuitka 与 `requirements.txt` 由下面的 `packaging/linux/build_linux.sh` 自动安装到项目内的 `.build-venv`，不需要全局 `pip install`（新版 Ubuntu 的 `externally-managed-environment` 限制也不会影响脚本）。

Zig 不是 Python 编译器：它不能直接把 `.py` 文件编译成 exe，只提供 Zig 语言、C/C++ 编译和链接能力。这里由 Nuitka 解析并编译 Python、生成 C 代码，再由 Zig 编译这些 C 代码；Windows 命令中的 `--zig` 已经是把 Zig 用作 C 后端，不需要（也不能）用它替换 Nuitka 本身。

## 4.3 Windows 打包命令

在项目目录执行（Python 路径与 Zig 路径按实际安装位置调整；如果 `zig` 已在 PATH 中可省略 `set "CC=..."`）：

```bat
set "PY=D:\envs\dns\python.exe"
set "CC=D:\envs\dns\Lib\site-packages\ziglang\zig.exe"
set "NUITKA_CACHE_DIR=%CD%\.nuitka-cache"
%PY% -m nuitka --zig --assume-yes-for-downloads --onefile --lto=auto --jobs=-1 ^
    --include-package=crypto ^
    --include-package=resolvers ^
    --include-data-dir=rules=rules ^
    --include-data-dir=assets=assets ^
    --windows-console-mode=force ^
    --windows-icon-from-ico=assets/ECHGUARD.ico ^
    --product-name=ECHGUARD ^
    --product-version=1.0.6 ^
    --file-version=1.0.6 ^
    --output-dir=dist ^
    --output-filename=ECHGUARD.exe ^
    main.py
```

也可以直接运行一键脚本（自动查找 `ziglang` 包内的 `zig.exe`、生成 `dist\ECHGUARD-windows-x64\` 并压缩为 `ECHGUARD-windows-x64-1.0.6.7z`）。解压后的初始目录只有 `ECHGUARD.exe`、`config.yaml`、`logs` 三项，首次运行后生成 `certs`：

```bat
packaging\windows\build_win.bat
```

说明：`--onefile` 把 Python 依赖、规则、图标打进单个可执行文件；`config.yaml` 不打包进 exe，必须和 exe 放在同一目录，`logs` 由程序运行时创建，`certs` 由程序首次启动时在 exe 旁自动生成。安装 `zstandard`（`nuitka[onefile]` 已包含）后 Nuitka 会压缩单文件，产物更小、启动解压更快。`--windows-console-mode=force` 保留控制台窗口，才能最小化到托盘。Python 3.13 + Zig 0.16/0.17 下实测 `--lto=yes` 会在 `lld-link` 阶段报未定义符号，因此 Windows 命令使用 `--lto=auto`（对 Zig 实际不启用 LTO）；如果已安装 MSVC Build Tools，可把 `--zig` 换成 `--msvc=latest` 并用 `--lto=yes` 获得链接时优化。仓库未包含 `openssl-4.0.0-Windows-x64` 目录；如启用 ECH 需要自行下载 OpenSSL 4.0 x64，在打包命令中加 `--include-data-dir=openssl-4.0.0-Windows-x64=openssl-4.0.0-Windows-x64`，并把 `config.yaml` 的 `tls.openssl4_dll_path` 改成相对路径 `openssl-4.0.0-Windows-x64`（程序会在 exe 目录或解包资源目录中查找）。测试或受限环境中可设置 `ECHGUARD_NO_ELEVATE=1` 跳过自动提权（低端口与 ARP 防护可能不可用）。

## 4.4 Debian / Ubuntu（Linux）打包命令

在 Debian 或 Ubuntu 上执行（脚本会创建 `.build-venv`、安装 `requirements.txt` 与 Nuitka、编译并生成 `.deb` 与 `.tar.gz`）：

```bash
bash packaging/linux/build_linux.sh
```

输出：

- `dist-linux/echguard-debian-amd64.deb`（在 Debian 上）或 `dist-linux/echguard-ubuntu-amd64.deb`（在 Ubuntu 上）
- `dist-linux/echguard-linux-amd64.tar.gz`

等价的核心 Nuitka 命令（Linux 无 `--mingw64`、无 Windows 图标/控制台参数）：

```bash
python3 -m nuitka --onefile --lto=yes --jobs="$(nproc)" \
    --include-package=crypto \
    --include-package=resolvers \
    --include-data-dir=rules=rules \
    --include-data-dir=assets=assets \
    --output-dir=dist-linux/build \
    --output-filename=echguard \
    main.py
```

安装与开机自启：

```bash
# Debian 上：
sudo apt-get install -y ./dist-linux/echguard-debian-amd64.deb
# Ubuntu 上：
sudo apt-get install -y ./dist-linux/echguard-ubuntu-amd64.deb
```

`.deb` 安装后 `/opt/echguard` 初始同样只有三项：`echguard`、`config.yaml`、`logs`；服务启动时会在 `/opt/echguard/certs` 自动生成证书（服务以 root 运行）。规则、图标和依赖都打进可执行文件，证书不打包。`postinst` 会自动执行 `systemctl daemon-reload`、`systemctl enable echguard.service` 并启动服务。管理脚本不在程序目录里，而是安装到 `/usr/bin/echguard-manage`。常用管理命令：

```bash
sudo echguard-manage status
sudo echguard-manage start|stop|restart
sudo echguard-manage enable|disable
sudo echguard-manage logs
```

`dist-linux/echguard-linux-amd64.tar.gz` 初始只包含 `echguard`、`config.yaml`、`logs` 三项，解压后进入该目录可直接运行 `./echguard`；首次运行会在当前目录生成 `certs/`。需要 systemd 开机自启时使用 `.deb` 安装；源码目录里的 `packaging/linux/manage.sh` 仍可用于写入/管理 systemd 服务。

注意：Nuitka 生成的 Linux 程序依赖构建机的 glibc，只能运行在 glibc 相同或更新的系统上；要兼容更老的 Debian/Ubuntu，请在仍维护且较旧的发行版（例如 Debian 12 / Ubuntu 22.04）上构建。本仓库不包含 Linux 编译产物；需要在 Linux 上运行上述脚本生成 `.deb` / `.tar.gz`。

# 5. 在win11上使用加密dns本地服务


<img width="833" height="457" alt="图片" src="https://github.com/user-attachments/assets/9aa0cbee-0e6c-4913-bb14-b7dac47b18ab" />

第二步：
<img width="525" height="358" alt="图片" src="https://github.com/user-attachments/assets/9571d242-ed12-417b-aaca-b60b7dcbd414" />

第三步：
<img width="522" height="389" alt="图片" src="https://github.com/user-attachments/assets/12079fd5-46e1-4f23-bd3f-4f788087cb7c" />


为什么不用单个加密dns？
答：单个加密dns不支持全链路tls加密非常容易被中间人攻击，网卡加载网页缓慢或直接加载不了都是因为被中间人攻击。

## 1. IPV4设置参考：

首选DNS：127.0.0.1

DNS over HTTPS：开（手动模板）

DNS over HTTPS 模板：https://127.0.0.1:8443/dns-query
备用：
首选DNS：1.12.12.12 （腾讯DNSPod）

DNS over HTTPS：开（手动模板）

DNS over HTTPS 模板：https://doh.pub/dns-query （这个模板的意思对应上面的DNS地址，要是同一家的才行，这个就是DNSPod的DoH服务器）

## 2. IPV6设置参考

首选DNS：::1 （英文的冒号）

DNS over HTTPS：开（手动模板）

DNS over HTTPS 模板：https://[::1]:8443/dns-query

备用：
首选DNS：2400:3200::1 （腾讯DNSPod）

DNS over HTTPS：开（手动模板）

DNS over HTTPS 模板：https://dns.alidns.com/dns-query


# 待添加功能

无
