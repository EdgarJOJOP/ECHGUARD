"""证书序列号与 Windows 根存储扫描告警的回归测试。"""

from __future__ import annotations

import hashlib
import unittest
import warnings
from datetime import datetime, timedelta, timezone
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.utils import CryptographyDeprecationWarning
from cryptography.x509.oid import NameOID

import cert_bootstrap as cb


def _read_tlv(data: bytes, offset: int):
    tag = data[offset]
    offset += 1
    first = data[offset]
    offset += 1
    if first & 0x80:
        width = first & 0x7F
        length = int.from_bytes(data[offset:offset + width], "big")
        offset += width
    else:
        length = first
    return tag, offset, length


def _make_cert_with_serial(serial: int) -> bytes:
    """先用 cryptography 合法构建证书，再把 TBS 的 INTEGER 值改成边界序列号。

    cryptography 50 的 CertificateBuilder 已拒绝构造非正序列号；但 Windows
    根存储里的旧第三方证书确实带有 0 或负数序列号，解析器仍会发出弃用告警。
    这里只做字节级测试夹具，不用于生成产品证书。
    """
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "serial-boundary.test")])
    now = datetime.now(timezone.utc)
    valid = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(
        key.public_key()
    ).serial_number(1).not_valid_before(
        now - timedelta(minutes=1)
    ).not_valid_after(
        now + timedelta(days=1)
    ).sign(key, hashes.SHA256())
    der = bytearray(valid.public_bytes(serialization.Encoding.DER))
    tag, content, _ = _read_tlv(der, 0)
    if tag != 0x30:
        raise AssertionError("certificate is not a SEQUENCE")
    tag, tbs, _ = _read_tlv(der, content)
    if tag != 0x30:
        raise AssertionError("TBSCertificate is not a SEQUENCE")
    tag, pos, length = _read_tlv(der, tbs)
    if tag == 0xA0:  # 显式 version [0]
        tag, pos, length = _read_tlv(der, pos + length)
    if tag != 0x02 or length != 1:
        raise AssertionError("expected a one-byte serial INTEGER")
    der[pos] = serial & 0xFF
    return bytes(der)


class CertificateSerialRegressionTests(unittest.TestCase):
    def test_generated_certificate_has_positive_serial(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            cert_pem, _ = cb._build_certificate(days=1)
            cert = x509.load_pem_x509_certificate(cert_pem)
            self.assertGreater(cert.serial_number, 0)
            self.assertTrue(cb.is_echguard_generated(cert))
        self.assertEqual(caught, [])

    def test_parser_reproduces_cryptography_warning_for_zero_and_negative_serial(self):
        for serial in (0, 0xFF):
            with self.subTest(serial=serial):
                der = _make_cert_with_serial(serial)
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    obj = x509.load_der_x509_certificate(der)
                    self.assertLessEqual(obj.serial_number, 0)
                self.assertTrue(
                    any(isinstance(w.message, CryptographyDeprecationWarning) for w in caught),
                    "fixture must trigger the warning seen in the startup log",
                )

    def test_store_loader_suppresses_only_expected_third_party_warning(self):
        for serial in (0, 0xFF):
            with self.subTest(serial=serial):
                der = _make_cert_with_serial(serial)
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    obj = cb._load_root_store_certificate(der)
                    # 这里读取 serial_number 可能再次触发同类告警；只验证调用
                    # 清理 helper 本身不产生告警，因此不在此处访问该属性。
                    self.assertIsInstance(obj, x509.Certificate)
                self.assertEqual(caught, [])
                self.assertFalse(cb.is_echguard_generated(obj))

    def test_store_loader_does_not_hide_other_warnings_or_malformed_input(self):
        def fake_loader(der):
            warnings.warn("unrelated loader warning", UserWarning, stacklevel=2)
            return object()

        with mock.patch.object(cb.x509, "load_der_x509_certificate", fake_loader):
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                self.assertIsNotNone(cb._load_root_store_certificate(b"sentinel"))
            self.assertEqual(len(caught), 1)
            self.assertIsInstance(caught[0].message, UserWarning)
        with self.assertRaises(ValueError):
            cb._load_root_store_certificate(b"not-a-certificate")

    def test_windows_sync_scans_legacy_root_without_warning_or_deleting_it(self):
        legacy_der = _make_cert_with_serial(0)
        active_pem, _ = cb._build_certificate(days=1)
        active_der = x509.load_pem_x509_certificate(active_pem).public_bytes(
            serialization.Encoding.DER
        )
        active = cb._ActiveCert(
            path=cb.Path("active.crt"),
            der=active_der,
            cert=x509.load_der_x509_certificate(active_der),
            sha1=hashlib.sha1(active_der).hexdigest().upper(),
            sha256=hashlib.sha256(active_der).hexdigest(),
        )
        crypt32 = mock.MagicMock()
        delete_matching = mock.Mock()
        add_der = mock.Mock(return_value=True)
        with mock.patch.multiple(
            cb,
            _win_crypt32=mock.Mock(return_value=crypt32),
            _is_windows_admin=mock.Mock(return_value=False),
            _win_open_root_store=mock.Mock(return_value=41),
            _win_list_der=mock.Mock(return_value=[legacy_der]),
            _win_add_der=add_der,
            _win_delete_matching=delete_matching,
        ):
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                result = cb._sync_windows([active])
        self.assertEqual(caught, [])
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.removed, [])
        delete_matching.assert_not_called()
        self.assertEqual(len(result.installed), 1)
        crypt32.CertCloseStore.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
