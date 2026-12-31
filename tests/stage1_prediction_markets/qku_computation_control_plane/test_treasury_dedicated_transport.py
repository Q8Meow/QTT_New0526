"""Synthetic two-ended TLS qualification on the retained Windows interpreter."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from src.qtt.service import treasury_dedicated_transport as transport


@cache
def _openssl_binding():
    import cffi

    dlls = Path(sys.base_prefix) / "DLLs"
    crypto_path = dlls / "libcrypto-3.dll"
    ssl_path = dlls / "libssl-3.dll"
    assert crypto_path.is_file() and ssl_path.is_file()
    ffi = cffi.FFI()
    ffi.cdef(transport.OPENSSL_ABI)
    ffi.cdef("long BIO_ctrl(BIO *, int, long, void *); int BIO_write(BIO *, const void *, int);")
    return ffi, ffi.dlopen(str(ssl_path)), ffi.dlopen(str(crypto_path))


def _synthetic_identity(name, *, server=False, key=None):
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = Ed25519PrivateKey.generate() if key is None else key
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Synthetic L09 {name}")])
    now = datetime.now(UTC)
    purpose = ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH
    certificate = (
        x509.CertificateBuilder()
        .issuer_name(subject)
        .subject_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(minutes=10))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([purpose]), critical=True)
        .sign(key, algorithm=None)
    )
    return transport.TLSIdentity(
        certificate.public_bytes(serialization.Encoding.DER),
        key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
    )


def _synthetic_material():
    return (*_openssl_binding(), _synthetic_identity("service", server=True),
            _synthetic_identity("proof"), _synthetic_identity("serving"))


def _policy(service, proof, serving, active_role):
    return transport.TLSPolicy(service.certificate_der, proof.certificate_der, serving.certificate_der, active_role)


def synthetic_tls(active_role="proof"):
    ffi, ssl, crypto, service, proof, serving = _synthetic_material()
    return transport.open_memory_tls(
        ffi, ssl, crypto, policy=_policy(service, proof, serving, active_role),
        client_identity=proof if active_role == "proof" else serving, service_identity=service,
    )


def test_mtls_exporter_and_authenticated_directional_close():
    ffi, ssl, crypto, service, proof, serving = _synthetic_material()
    policy = _policy(service, proof, serving, "proof")
    with transport.open_memory_tls(ffi, ssl, crypto, policy=policy,
                                   client_identity=proof, service_identity=service) as pair:
        assert pair.client.peer_pin == transport.certificate_pin(service.certificate_der)
        assert pair.server.peer_pin == transport.certificate_pin(proof.certificate_der)
        assert pair.client.exporter == pair.server.exporter and len(pair.client.exporter) == 32
        first_exporter = pair.client.exporter
        first = b"q" * 4095 + b"\n"
        assert pair.client.write(first) == 4096
        assert pair.server.input_available and pair.server.read_line() == first
        assert not pair.server.input_available
        assert pair.server.write(b"challenge\n") == 10
        assert pair.client.read_line() == b"challenge\n"
        assert pair.client.write(b"assertion\n") == 10
        pair.client.close_write()
        assert pair.server.read_line() == b"assertion\n"
        pair.server.require_eof()
        assert pair.server.write(b"result\n") == 7
        pair.server.close_write()
        assert pair.client.read_line() == b"result\n"
        pair.client.require_eof()
        assert pair.client.application_written == 4106
        assert pair.client.transport_written > pair.client.application_written
        assert pair.server.application_written == 17
    with transport.open_memory_tls(ffi, ssl, crypto, policy=policy,
                                   client_identity=proof, service_identity=service) as fresh:
        assert fresh.client.exporter != first_exporter


def test_mtls_rejects_any_client_except_exact_current_pin():
    from cryptography.hazmat.primitives.serialization import load_der_private_key

    ffi, ssl, crypto, service, proof, serving = _synthetic_material()
    proof_key = load_der_private_key(proof.private_key_der, password=None)
    repinned = _synthetic_identity("proof", key=proof_key)
    for role, client in (
        ("proof", serving), ("serving", proof), ("proof", _synthetic_identity("unknown")),
        ("serving", None), ("proof", repinned),
    ):
        with pytest.raises(transport.DedicatedTLSError, match="handshake refused"):
            transport.open_memory_tls(ffi, ssl, crypto, policy=_policy(service, proof, serving, role),
                                      client_identity=client, service_identity=service)


def test_mtls_rejects_wrong_service_closed_phase_and_shared_role_key():
    from cryptography.hazmat.primitives.serialization import load_der_private_key

    ffi, ssl, crypto, service, proof, serving = _synthetic_material()
    wrong = _synthetic_identity("alternate service", server=True)
    with pytest.raises(transport.DedicatedTLSError, match="handshake refused"):
        transport.open_memory_tls(ffi, ssl, crypto, policy=_policy(service, proof, serving, "proof"),
                                  client_identity=proof, service_identity=wrong)
    with pytest.raises(transport.DedicatedTLSError, match="no active TLS role"):
        transport.open_memory_tls(ffi, ssl, crypto, policy=_policy(service, proof, serving, None),
                                  client_identity=proof, service_identity=service)
    same_key = load_der_private_key(proof.private_key_der, password=None)
    duplicate = _synthetic_identity("other role certificate", key=same_key)
    with pytest.raises(transport.DedicatedTLSError, match="distinct keys"):
        transport.open_memory_tls(ffi, ssl, crypto, policy=_policy(service, proof, duplicate, "proof"),
                                  client_identity=proof, service_identity=service)
    with pytest.raises(transport.DedicatedTLSError, match="invalid certificate DER"):
        bad_policy = replace(_policy(service, proof, serving, "proof"), proof_certificate_der=b"\x30\x02\x00")
        transport.open_memory_tls(ffi, ssl, crypto, policy=bad_policy,
                                  client_identity=proof, service_identity=service)


def test_mtls_rejects_wrong_additional_or_missing_alpn():
    ffi, ssl, crypto, service, proof, serving = _synthetic_material()

    class WrongALPN:
        def __getattr__(self, name):
            return getattr(ssl, name)

        def SSL_CTX_set_alpn_protos(self, context, protocols, length):
            return ssl.SSL_CTX_set_alpn_protos(context, alpn_offer, len(alpn_offer))

    for alpn_offer in [b"\x05other", b"\x05other" + transport._ALPN_WIRE, b""]:
        with pytest.raises(transport.DedicatedTLSError, match="handshake refused"):
            transport.open_memory_tls(ffi, WrongALPN(), crypto, policy=_policy(service, proof, serving, "proof"),
                                      client_identity=proof, service_identity=service)


def test_mtls_rejects_tls_12_only_client():
    ffi, ssl, crypto, service, proof, serving = _synthetic_material()

    class TLS12Client:
        client_context = None

        def __getattr__(self, name):
            return getattr(ssl, name)

        def SSL_CTX_new_ex(self, *args):
            context = ssl.SSL_CTX_new_ex(*args)
            if self.client_context is None:
                self.client_context = context
            return context

        def SSL_CTX_ctrl(self, context, control, value, argument):
            if context == self.client_context and value == transport._TLS_1_3:
                value = 0x0303
            return ssl.SSL_CTX_ctrl(context, control, value, argument)

    with pytest.raises(transport.DedicatedTLSError, match="handshake refused"):
        transport.open_memory_tls(ffi, TLS12Client(), crypto, policy=_policy(service, proof, serving, "proof"),
                                  client_identity=proof, service_identity=service)


def test_bounded_input_rejects_extra_plaintext_and_truncated_tls():
    with synthetic_tls() as pair:
        pair.client.write(b"expected\nextra")
        pair.client.close_write()
        assert pair.server.read_line() == b"expected\n"
        with pytest.raises(transport.DedicatedTLSError, match="unexpected TLS application bytes"):
            pair.server.require_eof()
        with pytest.raises(transport.DedicatedTLSError, match="pair closed"):
            pair.server.write(b"must not send")
    with synthetic_tls() as pair:
        pair.client.write(b"expected\n")
        api = pair._api
        # BIO_C_SHUTDOWN_WR closes the raw memory writer without TLS close_notify.
        assert api.crypto.BIO_ctrl(pair.client._bio, 142, 0, api.ffi.NULL) == 1
        assert pair.server.read_line() == b"expected\n"
        with pytest.raises(transport.DedicatedTLSError, match="truncated"):
            pair.server.require_eof()
    with synthetic_tls() as pair:
        pair.client.close_write()
        api = pair._api
        assert api.crypto.BIO_write(pair.client._bio, b"extra", 5) == 5
        with pytest.raises(transport.DedicatedTLSError, match="after close_notify"):
            pair.server.require_eof()


def test_bounded_write_records_queued_ciphertext_even_on_incomplete_write():
    with synthetic_tls("serving") as pair:
        payload = b"x" * 32768
        assert pair.client.write(payload) == len(payload)
        assert pair.server.read_exact(len(payload)) == payload
        assert pair.client.application_written == len(payload)
    with synthetic_tls("serving") as pair:
        maximum = b"x" * 16384
        for _ in range(3):
            assert pair.client.write(maximum) == len(maximum)
        before = pair.client.transport_written
        with pytest.raises(transport.DedicatedTLSError, match="incomplete TLS application write"):
            pair.client.write(maximum)
        assert pair.client.application_written == 3 * len(maximum)
        assert pair.client.transport_written > before
    with synthetic_tls() as pair:
        pair.client.write(b"x" * 4096 + b"\n")
        with pytest.raises(transport.DedicatedTLSError, match="line exceeds limit"):
            pair.server.read_line()
