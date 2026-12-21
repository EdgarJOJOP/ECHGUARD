"""本地加密 DNS 监听地址解析与证书名称收集。

背景（2026-12 修复）：``server.doh.host`` / ``server.dot.host`` /
``server.doq.host`` 原来直接交给 ``asyncio.start_server``，而 DoT/DoQ 又强制
``family=AF_INET``。当用户把 host 写成解析到本机双栈的域名（例如 hosts 中
把 ``dns.example`` 同时映射到 127.0.0.1 和 ::1）时：

* DoH 的第一次 ``start_server(host=域名)`` 会同时占用 IPv4 与 IPv6，随后
  ``ipv6.host`` 的 ::1 监听必然 EADDRINUSE；HTTP/3 也重复绑定，而且
  ``_h3_listeners`` 只有 "IPv4" 键，IPv6 客户端拿不到 Alt-Svc；
* DoT/DoQ 的 IPv4 监听用 ``family=AF_INET``，域名只在 IPv4 生效，IPv6 仍
  使用独立的 ``ipv6.host``；
* 自动生成的证书 SAN 只有 localhost / 127.0.0.1 / ::1，不包含 host（以及
  DoT/DoQ 的 domain），客户端用域名校验证书会失败。

本模块把「配置中的 host / ipv6.host / domain」统一解析成：
  1. 按地址族拆分、去重后的监听目标（每个目标只绑定一次，不重复占用端口）；
  2. 证书应包含的 DNS 名称与 IP 地址。

所有解析都保留原始配置语义：host 是监听地址；IP 字面量按其地址族监听，
域名按其解析结果监听；只有启用 ``ipv6.enabled`` 时才绑定 IPv6 目标，并且
IPv6 目标由「host 解析出的 AAAA + ipv6.host」去重合并，因此 host 为域名时
IPv4 与 IPv6 使用同一个名称和证书。
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from dataclasses import dataclass
from typing import Any, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger("echguard.bind")

DEFAULT_LOCAL_DNS_NAMES = ("localhost",)
DEFAULT_LOCAL_IPS = ("127.0.0.1", "::1")


def strip_host_brackets(value: Any) -> str:
    """去掉 IPv6 字面量的方括号；只对合法 IP 字面量生效。"""
    text = str(value if value is not None else "").strip()
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        try:
            ipaddress.ip_address(inner.split("%", 1)[0])
            return inner
        except ValueError:
            return text
    return text


def parse_ip_literal(host: Any) -> Optional[ipaddress._BaseAddress]:
    """host 是 IPv4/IPv6 字面量时返回 ipaddress 对象，否则返回 None。"""
    text = strip_host_brackets(host)
    if not text or text.lower() == "localhost":
        return None
    # 去掉 Windows 链路本地地址的范围 ID 后再判断；绑定仍使用原文。
    try:
        return ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return None


def normalize_dns_name(name: Any) -> Optional[str]:
    """把配置里的服务名规范化为可放入证书 DNS SAN 的 ASCII 名称。

    返回 None 表示不是可用主机名（空值、IP 字面量、通配符、含非法字符）。
    """
    text = str(name if name is not None else "").strip()
    if not text:
        return None
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip()
    text = text.rstrip(".")
    if not text or "*" in text or any(ch.isspace() or ch in "/\\:@[]" for ch in text):
        return None
    if len(text) > 253:
        return None
    labels = text.split(".")
    if any(not label or len(label) > 63 for label in labels):
        return None
    try:
        # 逐标签 IDNA（内置 codec，不需要第三方 idna 包）。
        ascii_name = ".".join(
            label.encode("idna").decode("ascii") for label in labels
        ).lower()
    except Exception:
        return None
    if len(ascii_name) > 253:
        return None
    return ascii_name


def _identities_for_host(host: Any, *, allow_plain_hostname: bool = True):
    """返回 ``(dns_names, ip_addresses)`` 两个集合（host 可能为空/非法）。"""
    dns_names = set()
    ip_addresses = set()
    text = strip_host_brackets(host)
    if not text:
        return dns_names, ip_addresses
    ip = parse_ip_literal(text)
    if ip is not None:
        if not ip.is_unspecified:
            ip_addresses.add(str(ip))
        return dns_names, ip_addresses
    if allow_plain_hostname:
        name = normalize_dns_name(text)
        if name:
            dns_names.add(name)
    return dns_names, ip_addresses


def certificate_identities_for_config(config: Any):
    """收集配置要求本地 TLS 证书覆盖的 DNS 名称与 IP 地址。

    来源：
      * 默认 localhost / 127.0.0.1 / ::1（保持原有向后兼容）；
      * doh/dot/doq 的 host 与 ipv6.host 中的域名或具体 IP 地址；
      * dot/doq 的 domain（SNI/服务域名；旧实现只打印日志，没进证书）。

    不把 0.0.0.0 / :: 这类通配地址加入证书 SAN；它们不是可校验的名称。
    """
    dns_names = set(DEFAULT_LOCAL_DNS_NAMES)
    ip_addresses = set(DEFAULT_LOCAL_IPS)
    keys = (
        "doh_host", "doh_ipv6_host",
        "local_dot_host", "local_dot_ipv6_host", "local_dot_domain",
        "local_doq_host", "local_doq_ipv6_host", "local_doq_domain",
    )
    for key in keys:
        try:
            value = getattr(config, key)
        except Exception:
            continue
        names, ips = _identities_for_host(value)
        dns_names.update(names)
        ip_addresses.update(ips)
    return tuple(sorted(dns_names)), tuple(sorted(ip_addresses))


@dataclass(frozen=True)
class BindTarget:
    """一个实际要绑定的监听目标。"""

    family: str          # "IPv4" / "IPv6"
    address: str         # 用于 bind 的 IP 字面量（不带方括号）
    port: int
    display_host: str    # 日志/URL 中展示的配置名称或地址
    source: str          # "host" / "ipv6.host"


def format_url_host(host: str) -> str:
    """把监听显示名格式化为 URL authority 中的形式（IPv6 自动加方括号）。"""
    text = str(host)
    if parse_ip_literal(text) is not None and ":" in text and not text.startswith("["):
        return f"[{text}]"
    return text


def _is_unspecified_ip(ip_text: str) -> bool:
    ip = parse_ip_literal(ip_text)
    return ip is not None and ip.is_unspecified


def _dedupe_targets(targets: Sequence[BindTarget]) -> List[BindTarget]:
    """按 (family, address, port) 去重；通配地址覆盖同族的其它具体地址。"""
    deduped: List[BindTarget] = []
    seen = set()
    wildcards = set()
    for target in targets:
        if ":" in target.address or "." in target.address:
            key = (target.family, target.address.lower(), target.port)
            if key in seen:
                continue
            seen.add(key)
            if _is_unspecified_ip(target.address):
                wildcards.add((target.family, target.port))
            deduped.append(target)
    if not wildcards:
        return deduped
    return [
        t for t in deduped
        if _is_unspecified_ip(t.address) or (t.family, t.port) not in wildcards
    ]


def _sockaddr_ip(sockaddr) -> Optional[str]:
    try:
        raw = sockaddr[0]
        if isinstance(raw, bytes):
            raw = raw.decode("ascii")
        # getaddrinfo 的 IPv6 地址可能带 %scope，保留 scope 供 bind 使用。
        if "%" in raw:
            raw = raw.split("%", 1)[0]
        ip = ipaddress.ip_address(raw)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ip)
    except Exception:
        return None


async def resolve_bind_targets(
    loop: asyncio.AbstractEventLoop,
    primary_host: Any,
    primary_port: int,
    ipv6_enabled: bool,
    ipv6_host: Any = "::1",
    ipv6_port: Optional[int] = None,
) -> List[BindTarget]:
    """把配置中的主 host 与 ipv6.host 解析为实际绑定目标。

    行为要点：
      * 主 host 是 IP 字面量：只绑定该地址；IPv4 字面量不会覆盖 IPv6，随后
        仍按 ``ipv6.host`` 绑定可选 IPv6。
      * 主 host 是域名：按 A/AAAA 分别解析并绑定；只有 ``ipv6_enabled`` 为
        True 时才加入 AAAA。IPv4 使用 ``primary_port``，IPv6 使用
        ``ipv6_port``（缺省与 primary_port 相同）。
      * ``ipv6_enabled`` 为 True 时，再解析 ``ipv6_host`` 并与域名 AAAA 去重；
        同一个 ::1 只绑定一次，因此不会再出现重复绑定 EADDRINUSE。
      * 解析失败的主域名会抛出 OSError（与原先 start_server 的失败语义一致）；
        ``ipv6.host`` 解析失败只记录警告（IPv4 服务仍可运行）。
    """
    raw_primary = str(primary_host if primary_host is not None else "").strip()
    primary = strip_host_brackets(raw_primary)
    if not primary:
        raise OSError("监听 host 为空")
    primary_port = int(primary_port)
    v6_port = int(ipv6_port if ipv6_port is not None else primary_port)

    targets: List[BindTarget] = []
    primary_ip = parse_ip_literal(primary)

    async def _resolve(hostname: str, port: int) -> list:
        try:
            return await loop.getaddrinfo(
                hostname, port, family=socket.AF_UNSPEC,
                type=socket.SOCK_STREAM, proto=0,
            )
        except (OSError, UnicodeError) as exc:
            raise OSError("无法解析监听地址 %r: %s" % (hostname, exc)) from exc

    if primary_ip is not None:
        family = "IPv6" if primary_ip.version == 6 else "IPv4"
        # 域名 host 的 AAAA 必须由 ipv6.enabled 控制；主 host 写 IPv6 字面量
        # 也遵循同一个开关（旧 DoH 会无视开关绑定，DoT 又会 AF_INET 失败）。
        if family == "IPv4":
            targets.append(BindTarget("IPv4", primary, primary_port, raw_primary, "host"))
        elif ipv6_enabled:
            targets.append(BindTarget("IPv6", primary, primary_port, raw_primary, "host"))
    else:
        infos = await _resolve(primary, primary_port)
        saw_any = False
        for family_obj, _type, _proto, _canon, sockaddr in infos:
            if family_obj not in (socket.AF_INET, socket.AF_INET6):
                continue
            addr = _sockaddr_ip(sockaddr)
            if not addr:
                continue
            if family_obj == socket.AF_INET:
                saw_any = True
                targets.append(BindTarget("IPv4", addr, primary_port, raw_primary, "host"))
            elif ipv6_enabled:
                saw_any = True
                targets.append(BindTarget("IPv6", addr, v6_port, raw_primary, "host"))
        if not saw_any:
            # 域名只解析出 IPv6 但 ipv6.enabled=False：没有可用监听目标。
            raise OSError(
                "监听地址 %r 没有可用的 IPv4 地址%s" % (
                    raw_primary, "" if ipv6_enabled else "（IPv6 未启用）"))

    if ipv6_enabled:
        raw_v6 = str(ipv6_host if ipv6_host is not None else "").strip() or "::1"
        v6 = strip_host_brackets(raw_v6)
        v6_ip = parse_ip_literal(v6)
        try:
            if v6_ip is not None:
                if v6_ip.version == 6:
                    targets.append(BindTarget("IPv6", v6, v6_port, raw_v6, "ipv6.host"))
                else:
                    logger.warning("server.<proto>.ipv6.host=%r 不是 IPv6 地址，已忽略", raw_v6)
            else:
                infos = await _resolve(v6, v6_port)
                found = False
                for family_obj, _type, _proto, _canon, sockaddr in infos:
                    if family_obj != socket.AF_INET6:
                        continue
                    addr = _sockaddr_ip(sockaddr)
                    if addr:
                        found = True
                        targets.append(BindTarget("IPv6", addr, v6_port, raw_v6, "ipv6.host"))
                if not found:
                    logger.warning("server.<proto>.ipv6.host=%r 未解析到 IPv6 地址，已跳过", raw_v6)
        except OSError as exc:
            # 显式 IPv4 服务仍可用；IPv6 解析失败只跳过 IPv6。
            logger.warning("解析 server.<proto>.ipv6.host=%r 失败，已跳过 IPv6: %s", raw_v6, exc)

    return _dedupe_targets(targets)


def is_loopback_address(address: str) -> bool:
    """是否为回环绑定地址（IPv4 127/8、IPv6 ::1 或 IPv4-mapped 回环）。"""
    try:
        text = address.split("%", 1)[0]
        if text.startswith("[") and text.endswith("]"):
            text = text[1:-1]
        ip = ipaddress.ip_address(text)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        return bool(ip.is_loopback)
    except ValueError:
        return False


__all__ = [
    "BindTarget",
    "certificate_identities_for_config",
    "format_url_host",
    "is_loopback_address",
    "normalize_dns_name",
    "parse_ip_literal",
    "resolve_bind_targets",
    "strip_host_brackets",
]
