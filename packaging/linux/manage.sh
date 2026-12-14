#!/usr/bin/env bash
# echguard Linux 服务管理脚本（Debian / Ubuntu 等 systemd 发行版）
#
# 用法：
#   sudo ./manage.sh install     # 把当前目录的独立程序安装到 /opt 并设为开机自启、立即启动
#   sudo ./manage.sh enable      # 设为开机自启并立即启动
#   sudo ./manage.sh disable     # 取消开机自启（不停止当前服务）
#   sudo ./manage.sh start|stop|restart|status|logs
#
# .deb 安装后本脚本位于 /usr/bin/echguard-manage，可直接执行：
#   sudo echguard-manage status
set -Eeuo pipefail

APP_DIR="${APP_DIR:-/opt/echguard}"
SERVICE_NAME="echguard"
UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_PATH="${APP_DIR}/echguard"

usage() {
    cat <<'EOF'
用法: sudo echguard-manage <命令>（源码目录也可 sudo ./manage.sh）

命令:
  install    把当前目录的单文件程序连同 config.yaml/logs 安装到 /opt/echguard，
             写入 systemd 服务，设置开机自启并立即启动（适用于 tar.gz 解压目录）
  install-unit  只写入 systemd 服务并设置开机自启、立即启动（程序需已在 /opt/echguard）
  enable     设置开机自启（systemctl enable --now）
  disable    取消开机自启（systemctl disable；不停止当前服务）
  start      启动服务
  stop       停止服务
  restart    重启服务
  status     查看服务状态
  logs       实时查看日志（journalctl -u echguard -f）
EOF
}

need_root() {
    if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
        echo "错误：请使用 root 运行，例如: sudo $0 $*" >&2
        exit 1
    fi
}

need_systemd() {
    if ! command -v systemctl >/dev/null 2>&1; then
        echo "错误：未找到 systemctl（当前系统可能不是 systemd 发行版）" >&2
        exit 1
    fi
    if [[ ! -d /run/systemd/system ]]; then
        echo "错误：systemd 当前未运行（容器或 WSL 中请手动启动程序）" >&2
        exit 1
    fi
}

write_unit() {
    mkdir -p "$(dirname "${UNIT_PATH}")"
    cat > "${UNIT_PATH}" <<EOF
[Unit]
Description=ECHGUARD encrypted DNS proxy
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=${APP_DIR}
Environment=ECHGUARD_CONFIG=${APP_DIR}/config.yaml
ExecStart=${APP_DIR}/echguard
Restart=on-failure
RestartSec=5s
KillMode=process
LimitNOFILE=1048576
NoNewPrivileges=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
}

install_unit() {
    need_root "$@"
    need_systemd
    if [[ ! -x "${BIN_PATH}" ]]; then
        echo "错误：未找到可执行文件 ${BIN_PATH}" >&2
        exit 1
    fi
    write_unit
    systemctl enable --now "${SERVICE_NAME}.service"
    echo "[OK] 已设置开机自启并启动: ${SERVICE_NAME}.service"
}

install_app() {
    need_root "$@"
    if [[ ! -x "${SCRIPT_DIR}/echguard" ]]; then
        # .deb 安装后本脚本位于 /usr/bin，程序已经安装到 APP_DIR。
        if [[ -x "${BIN_PATH}" ]]; then
            echo "[OK] 程序已安装在 ${APP_DIR}，直接写入服务并设置开机自启。"
            install_unit "$@"
            return 0
        fi
        echo "错误：当前目录没有 echguard 可执行文件。" >&2
        echo "      请先运行 packaging/linux/build_linux.sh，或使用 .deb 安装。" >&2
        exit 1
    fi
    mkdir -p "${APP_DIR}"
    if [[ "${SCRIPT_DIR}" != "${APP_DIR}" ]]; then
        cp -a "${SCRIPT_DIR}/." "${APP_DIR}/"
    fi
    chmod 755 "${BIN_PATH}"
    install_unit "$@"
}

cmd="${1:-status}"
case "${cmd}" in
    install)
        install_app "$@"
        ;;
    install-unit)
        install_unit "$@"
        ;;
    enable)
        need_root "$@"
        need_systemd
        systemctl enable --now "${SERVICE_NAME}.service"
        ;;
    disable)
        need_root "$@"
        need_systemd
        systemctl disable "${SERVICE_NAME}.service"
        ;;
    start)
        need_root "$@"
        need_systemd
        systemctl start "${SERVICE_NAME}.service"
        ;;
    stop)
        need_root "$@"
        need_systemd
        systemctl stop "${SERVICE_NAME}.service"
        ;;
    restart)
        need_root "$@"
        need_systemd
        systemctl restart "${SERVICE_NAME}.service"
        ;;
    status)
        need_systemd
        systemctl status --no-pager "${SERVICE_NAME}.service"
        ;;
    logs)
        need_systemd
        journalctl -u "${SERVICE_NAME}.service" -f
        ;;
    -h|--help|help)
        usage
        ;;
    *)
        usage >&2
        exit 2
        ;;
esac
