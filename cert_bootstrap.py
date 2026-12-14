"""本地 TLS 证书自动生成与校验。

打包后的程序不再携带证书。程序启动时会在可执行文件所在目录的
``certs/`` 下检查 ``localhost.crt`` / ``localhost.key``；文件缺失、
损坏、过期或密钥不匹配时，按仓库 ``证书创建命令.txt`` 的参数自动生成：

    openssl req -x509 -nodes -days 365 \
        -newkey ec -pkeyopt ec_paramgen_curve:secp384r1 \
        -keyout certs/localhost.key -out certs/localhost.crt \
        -sha384 -config openssl.conf -extensions v3_req

生成参数固定为 secp384r1、SHA-384、365 天、CN=localhost，SAN 包含
localhost / 127.0.0.1 / ::1，扩展与 openssl.conf 的 v3_req 保持一致。

说明：pyOpenSSL 26.x 的 ``OpenSSL.crypto`` 已弃用 X509 扩展接口（且不再
提供 X509Extension），所以证书构建使用 pyOpenSSL 底层依赖的
``cryptography``；现有证书的解析、私钥读取和公私钥匹配仍使用 pyOpenSSL。
这样运行时不需要安装 openssl 命令行工具，也不需要打包证书。
"""

from __future__ import annotations

import ipaddress
import logging
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, List, Tuple

from OpenSSL import crypto
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

logger = logging.getLogger("echguard.cert")

CERT_DAYS = 365
CERT_FILE = "localhost.crt"
KEY_FILE = "localhost.key"
SUBJECT_CN = "localhost"
EC_CURVE = ec.SECP384R1()
DIGEST = hashes.SHA384()
# 与 openssl.conf 的 [v3_req] 对应。
KEY_USAGE = dict(
    digital_signature=True,
    content_commitment=False,
    key_encipherment=False,
    data_encipherment=False,
    key_agreement=True,
    key_cert_sign=True,
    crl_sign=True,
    encipher_only=False,
    decipher_only=False,
)


class CertificateBootstrapError(RuntimeError):
    """证书目录创建或证书生成/写入失败。"""


def default_cert_paths(app_dir: os.PathLike | str) -> Tuple[Path, Path]:
    """返回 ``<app_dir>/certs`` 下的默认证书与私钥路径。"""
    certs_dir = Path(app_dir).expanduser() / "certs"
    return certs_dir / CERT_FILE, certs_dir / KEY_FILE


def configured_certificate_pairs(config: Any) -> List[Tuple[Path, Path]]:
    """从 Config 中取出 DoH/DoT/DoQ 的证书路径并去重。"""
    getters = (
        ("doh_cert_path", "doh_key_path"),
        ("local_dot_cert_path", "local_dot_key_path"),
        ("local_doq_cert_path", "local_doq_key_path"),
    )
    pairs: List[Tuple[Path, Path]] = []
    seen = set()
    for cert_attr, key_attr in getters:
        try:
            cert_path = Path(str(getattr(config, cert_attr))).expanduser()
            key_path = Path(str(getattr(config, key_attr))).expanduser()
        except Exception as exc:
            logger.warning("读取 %s/%s 证书路径失败: %s", cert_attr, key_attr, exc)
            continue
        dedupe_key = (
            os.path.normcase(str(cert_path.resolve(strict=False))),
            os.path.normcase(str(key_path.resolve(strict=False))),
        )
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        pairs.append((cert_path, key_path))
    return pairs


def _existing_problem(cert_path: Path, key_path: Path) -> str | None:
    """返回现有证书对不可用原因；None 表示可以复用。"""
    if not cert_path.is_file() or not key_path.is_file():
        if not cert_path.is_file():
            return "缺少证书文件"
        return "缺少私钥文件"
    try:
        cert_bytes = cert_path.read_bytes()
        key_bytes = key_path.read_bytes()
    except OSError as exc:
        return "无法读取文件: %s" % exc
    try:
        cert = crypto.load_certificate(crypto.FILETYPE_PEM, cert_bytes)
        key = crypto.load_privatekey(crypto.FILETYPE_PEM, key_bytes)
    except Exception as exc:
        return "PEM 解析失败: %s" % exc
    try:
        cert_pub = cert.get_pubkey().to_cryptography_key()
        key_pub = key.to_cryptography_key().public_key()
        if cert_pub != key_pub:
            return "证书公钥与私钥不匹配"
        cert_obj = cert.to_cryptography()
        now = datetime.now(timezone.utc)
        if now < cert_obj.not_valid_before_utc or now >= cert_obj.not_valid_after_utc:
            return "证书已过期或尚未生效"
    except Exception as exc:
        return "证书校验失败: %s" % exc
    return None


def _build_certificate(days: int = CERT_DAYS) -> Tuple[bytes, bytes]:
    """生成 EC secp384r1 / SHA-384 的自签证书，返回 (证书 PEM, 私钥 PEM)。"""
    now = datetime.now(timezone.utc)
    key = ec.generate_private_key(EC_CURVE)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SUBJECT_CN)])
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None), critical=True
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=KEY_USAGE["digital_signature"],
                content_commitment=KEY_USAGE["content_commitment"],
                key_encipherment=KEY_USAGE["key_encipherment"],
                data_encipherment=KEY_USAGE["data_encipherment"],
                key_agreement=KEY_USAGE["key_agreement"],
                key_cert_sign=KEY_USAGE["key_cert_sign"],
                crl_sign=KEY_USAGE["crl_sign"],
                encipher_only=KEY_USAGE["encipher_only"],
                decipher_only=KEY_USAGE["decipher_only"],
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                    x509.IPAddress(ipaddress.IPv6Address("::1")),
                ]
            ),
            critical=False,
        )
    )
    cert = builder.sign(key, DIGEST)
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    return cert_pem, key_pem


def _write_atomic(path: Path, data: bytes, mode: int) -> None:
    """写入临时文件后原子替换；失败时清理临时文件。"""
    fd, tmp_name = tempfile.mkstemp(
        prefix=".%s." % path.name, suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(tmp_path, mode)
        except OSError:
            pass
        os.replace(tmp_path, path)
        try:
            os.chmod(path, mode)
        except OSError:
            pass
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    finally:
        # os.replace 成功后 tmp_path 已不存在；保留这个兜底清理。
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


def ensure_local_certificate(
    cert_path: os.PathLike | str,
    key_path: os.PathLike | str,
    *,
    days: int = CERT_DAYS,
) -> bool:
    """确保指定证书对可用；返回 True 表示本次新生成了证书。

    已存在且有效（PEM 可读、公私钥匹配、当前时间在有效期内）时保持原文件
    不动。缺失任一文件、损坏、过期或密钥不匹配时重新生成并原子替换。
    """
    cert = Path(cert_path).expanduser()
    key = Path(key_path).expanduser()
    if str(cert.resolve(strict=False)) == str(key.resolve(strict=False)):
        raise CertificateBootstrapError("证书和私钥不能使用同一个路径: %s" % cert)

    problem = _existing_problem(cert, key)
    if problem is None:
        logger.debug("本地 TLS 证书有效，复用: %s", cert)
        return False
    logger.warning("本地 TLS 证书需要重新生成（%s）: %s / %s", problem, cert, key)

    try:
        if int(days) <= 0:
            raise ValueError("证书有效期天数必须大于 0")
        cert.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        key.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        cert_pem, key_pem = _build_certificate(days=int(days))
        # 先写私钥再写证书；中途失败时下次启动会因为证书对不完整而重新生成。
        _write_atomic(key, key_pem, 0o600)
        _write_atomic(cert, cert_pem, 0o644)
    except Exception as exc:
        raise CertificateBootstrapError(
            "无法生成/写入本地证书 %s / %s: %s" % (cert, key, exc)
        ) from exc

    logger.info("已自动生成本地 TLS 证书: %s / %s（%d 天）", cert, key, days)
    return True


def ensure_certificates_for_config(config: Any) -> List[bool]:
    """确保 config 中 DoH/DoT/DoQ 使用的本地证书对全部可用。"""
    results: List[bool] = []
    pairs = configured_certificate_pairs(config)
    if not pairs:
        logger.warning("配置中没有可用的本地证书路径")
        return results
    for cert, key in pairs:
        results.append(ensure_local_certificate(cert, key))
    return results


__all__ = [
    "CertificateBootstrapError",
    "configured_certificate_pairs",
    "default_cert_paths",
    "ensure_certificates_for_config",
    "ensure_local_certificate",
]
