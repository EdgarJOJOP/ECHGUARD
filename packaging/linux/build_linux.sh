#!/usr/bin/env bash
# 在 Debian / Ubuntu（x86_64/arm64 等 dpkg 架构）上构建 Nuitka 单文件程序和 .deb。
#
# 用法（在项目根目录或任意目录执行均可）：
#   bash packaging/linux/build_linux.sh
# 可选环境变量：
#   PYTHON=python3.12       指定构建用 Python
#   VERSION=1.0.2           包版本
#   NUITKA_LTO=yes|no       是否启用 LTO（默认 yes）
#   JOBS=4                  并行编译数（默认 CPU-1）
#   OUT_DIR=dist-linux      输出目录
#
# 建议在目标系统允许的最旧发行版上构建（glibc 只能向前兼容）：
#   兼容 Debian 12 / Ubuntu 22.04 及更新版本，可在 Debian 12 或 Ubuntu 22.04 上构建。
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
VERSION="${VERSION:-1.0.2}"
PYTHON="${PYTHON:-python3}"
OUT_DIR="${OUT_DIR:-${ROOT_DIR}/dist-linux}"
NUITKA_LTO="${NUITKA_LTO:-yes}"

if [[ "$(uname -s)" != "Linux" ]]; then
    echo "错误：本脚本必须在 Debian / Ubuntu 等 Linux 上运行（Nuitka 不能交叉编译 Linux 二进制）。" >&2
    exit 1
fi

for tool in dpkg-deb dpkg gcc patchelf; do
    if ! command -v "${tool}" >/dev/null 2>&1; then
        echo "错误：缺少 ${tool}。请先安装：" >&2
        echo "  sudo apt-get update" >&2
        echo "  sudo apt-get install -y python3 python3-venv python3-pip build-essential patchelf dpkg-dev" >&2
        exit 1
    fi
done

if [[ ! -f /etc/os-release ]]; then
    echo "错误：未找到 /etc/os-release，无法识别发行版。" >&2
    exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release
DISTRO_ID="${ID:-unknown}"
DISTRO_VERSION="${VERSION_ID:-unknown}"
ARCH="$(dpkg --print-architecture)"

printf '构建环境: %s %s (%s), Python=%s, Nuitka LTO=%s\n' \
    "${DISTRO_ID}" "${DISTRO_VERSION}" "${ARCH}" "${PYTHON}" "${NUITKA_LTO}"

cd "${ROOT_DIR}"

VENV_DIR="${ROOT_DIR}/.build-venv"
if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
    if ! "${PYTHON}" -m venv "${VENV_DIR}"; then
        echo "错误：创建 Python 虚拟环境失败。请安装 python3-venv（例如 sudo apt-get install -y python3-venv）。" >&2
        exit 1
    fi
fi
BUILD_PY="${VENV_DIR}/bin/python"
"${BUILD_PY}" -m pip install --upgrade pip wheel
# nuitka[onefile] 会安装 zstandard，用于压缩单文件产物
"${BUILD_PY}" -m pip install -r requirements.txt "nuitka[onefile]>=4.4.3"

if [[ -n "${JOBS:-}" ]]; then
    NU_JOB="$JOBS"
else
    NCPU="$(nproc 2>/dev/null || echo 2)"
    if [[ "${NCPU}" -gt 1 ]]; then
        NU_JOB="$((NCPU - 1))"
    else
        NU_JOB=1
    fi
fi

for icon in "assets/ECHGUARD.ico" "assets/ECHGUARD.png"; do
    if [[ ! -f "${ROOT_DIR}/${icon}" ]]; then
        echo "错误：缺少 ${icon}。请保留仓库自带的 assets/ 图标文件。" >&2
        exit 1
    fi
done

# 仓库不上传 rules/（本地规则可能含个人定制内容）。存在时打包，不存在时跳过，
# 程序仍会按 config.yaml 中的 rules_urls 下载远程规则。
RULES_ARGS=()
if [[ -d "${ROOT_DIR}/rules" ]]; then
    RULES_ARGS+=(--include-data-dir=rules=rules)
else
    echo "提示：未找到 rules/，跳过打包本地规则；远程规则仍可按 config.yaml 下载。"
fi

rm -rf "${OUT_DIR}/build"
mkdir -p "${OUT_DIR}/build"

"${BUILD_PY}" -m nuitka \
    --onefile \
    --assume-yes-for-downloads \
    --lto="${NUITKA_LTO}" \
    --jobs="${NU_JOB}" \
    --include-package=crypto \
    --include-package=resolvers \
    "${RULES_ARGS[@]}" \
    --include-data-dir=assets=assets \
    --product-name=ECHGUARD \
    --product-version="${VERSION}" \
    --output-dir="${OUT_DIR}/build" \
    --output-filename=echguard \
    main.py

BUILD_BIN="${OUT_DIR}/build/echguard"
if [[ ! -x "${BUILD_BIN}" ]]; then
    echo "错误：未找到 Nuitka 输出的单文件可执行程序: ${BUILD_BIN}" >&2
    exit 1
fi

STAGE="${OUT_DIR}/deb-stage"
rm -rf "${STAGE}"
mkdir -p "${STAGE}/DEBIAN" "${STAGE}/lib/systemd/system" \
         "${STAGE}/opt/echguard" "${STAGE}/usr/bin"
# /opt/echguard 只保留三项：可执行文件、config.yaml、logs。
# 证书不打包：程序启动时在 /opt/echguard/certs 自动生成（服务以 root 运行，目录可写）。
# 规则、图标等打进单文件程序；systemd 服务在 /lib/systemd/system，
# 管理命令安装到 /usr/bin，不在程序目录里放额外文件。
cp -a "${BUILD_BIN}" "${STAGE}/opt/echguard/echguard"
cp -a "${ROOT_DIR}/config.yaml" "${STAGE}/opt/echguard/config.yaml"
mkdir -p "${STAGE}/opt/echguard/logs"
chmod 755 "${STAGE}/opt/echguard/echguard"
cp -a "${ROOT_DIR}/packaging/linux/manage.sh" \
    "${STAGE}/usr/bin/echguard-manage"
chmod 755 "${STAGE}/usr/bin/echguard-manage"
cp -a "${ROOT_DIR}/packaging/linux/echguard.service" \
    "${STAGE}/lib/systemd/system/echguard.service"

cat > "${STAGE}/DEBIAN/control" <<EOF
Package: echguard
Version: ${VERSION}
Section: net
Priority: optional
Architecture: ${ARCH}
Depends: ca-certificates, libc6
Maintainer: echguard <echguard@localhost>
Homepage: https://github.com/EdgarJOJOP/ECHGUARD
Description: Encrypted DNS proxy with local DoH/DoT/DoQ service
 ECHGUARD encrypted DNS proxy with local DoH/DoT/DoQ
 servers, DNSSEC validation, caching, filtering, ARP/NDP protection.
EOF

cat > "${STAGE}/DEBIAN/conffiles" <<'EOF'
/opt/echguard/config.yaml
EOF

cat > "${STAGE}/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e

if [ "$1" = "configure" ]; then
    if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
        systemctl daemon-reload >/dev/null 2>&1 || true
        systemctl enable echguard.service >/dev/null 2>&1 || true
        systemctl restart echguard.service >/dev/null 2>&1 ||
            systemctl start echguard.service >/dev/null 2>&1 || true
    fi
fi

exit 0
EOF

cat > "${STAGE}/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e

if [ "$1" = "remove" ] || [ "$1" = "deconfigure" ]; then
    if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
        systemctl disable --now echguard.service >/dev/null 2>&1 || true
    fi
fi

exit 0
EOF

cat > "${STAGE}/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e

if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload >/dev/null 2>&1 || true
fi

exit 0
EOF

chmod 755 "${STAGE}/DEBIAN/postinst" "${STAGE}/DEBIAN/prerm" "${STAGE}/DEBIAN/postrm"
chmod 644 "${STAGE}/DEBIAN/control" "${STAGE}/DEBIAN/conffiles"

DEB_FILE="${OUT_DIR}/echguard-${DISTRO_ID}-${ARCH}.deb"
dpkg-deb --root-owner-group --build "${STAGE}" "${DEB_FILE}"

TAR_ROOT="${OUT_DIR}/echguard-linux-${ARCH}"
rm -rf "${TAR_ROOT}"
mkdir -p "${TAR_ROOT}"
cp -a "${STAGE}/opt/echguard/." "${TAR_ROOT}/"
TAR_FILE="${OUT_DIR}/echguard-linux-${ARCH}.tar.gz"
tar -czf "${TAR_FILE}" -C "${OUT_DIR}" "echguard-linux-${ARCH}"

echo
echo "构建完成："
echo "  ${DEB_FILE}"
echo "  ${TAR_FILE}"
echo
echo "安装 .deb（自动 systemctl 开机自启并启动）："
echo "  sudo apt-get install -y ${DEB_FILE}" 
echo "或："
echo "  sudo dpkg -i ${DEB_FILE} && sudo apt-get -f install -y"
echo
echo "管理（.deb 安装后）："
echo "  sudo echguard-manage status"
echo "  sudo echguard-manage enable|disable|start|stop|restart|logs"
