"""Offline dedicated Treasury transport over two bounded OpenSSL memory BIOs.

The caller supplies a trusted, already-bound OpenSSL 3 API. This module has no
network or library loader, credential store, timeout extension, or retry path.
"""

from contextlib import ExitStack
from dataclasses import dataclass, field
from hashlib import blake2b
from threading import RLock


# Public OpenSSL 3 ABI for an explicitly supplied in-memory qualification binding.
OPENSSL_ABI = """
typedef struct ssl_st SSL;
typedef struct ssl_ctx_st SSL_CTX;
typedef struct ssl_method_st SSL_METHOD;
typedef struct bio_st BIO;
typedef struct x509_st X509;
typedef struct x509_store_st X509_STORE;
typedef struct x509_store_ctx_st X509_STORE_CTX;
typedef struct evp_pkey_st EVP_PKEY;
typedef struct ossl_lib_ctx_st OSSL_LIB_CTX;
typedef struct ossl_provider_st OSSL_PROVIDER;
typedef int (*qtt_verify_cb)(int, X509_STORE_CTX *);
typedef int (*qtt_hello_cb)(SSL *, int *, void *);
typedef int (*qtt_alpn_cb)(SSL *, const unsigned char **, unsigned char *,
                           const unsigned char *, unsigned int, void *);

unsigned int OPENSSL_version_major(void);
void ERR_clear_error(void);
OSSL_LIB_CTX *OSSL_LIB_CTX_new(void);
void OSSL_LIB_CTX_free(OSSL_LIB_CTX *);
OSSL_PROVIDER *OSSL_PROVIDER_load(OSSL_LIB_CTX *, const char *);
int OSSL_PROVIDER_unload(OSSL_PROVIDER *);
int BIO_new_bio_pair(BIO **, size_t, BIO **, size_t);
size_t BIO_ctrl_pending(BIO *);
X509 *X509_new_ex(OSSL_LIB_CTX *, const char *);
X509 *d2i_X509(X509 **, const unsigned char **, long);
int i2d_X509(const X509 *, unsigned char **);
void X509_free(X509 *);
EVP_PKEY *X509_get0_pubkey(const X509 *);
int X509_STORE_add_cert(X509_STORE *, X509 *);
int X509_STORE_set_flags(X509_STORE *, unsigned long);
int X509_STORE_CTX_get_error_depth(const X509_STORE_CTX *);
X509 *X509_STORE_CTX_get0_cert(const X509_STORE_CTX *);
EVP_PKEY *d2i_AutoPrivateKey_ex(EVP_PKEY **, const unsigned char **, long, OSSL_LIB_CTX *, const char *);
int EVP_PKEY_eq(const EVP_PKEY *, const EVP_PKEY *);
int EVP_PKEY_get_raw_public_key(const EVP_PKEY *, unsigned char *, size_t *);
int EVP_PKEY_is_a(const EVP_PKEY *, const char *);
void EVP_PKEY_free(EVP_PKEY *);

const SSL_METHOD *TLS_method(void);
SSL_CTX *SSL_CTX_new_ex(OSSL_LIB_CTX *, const char *, const SSL_METHOD *);
void SSL_CTX_free(SSL_CTX *);
long SSL_CTX_ctrl(SSL_CTX *, int, long, void *);
uint64_t SSL_CTX_set_options(SSL_CTX *, uint64_t);
uint64_t SSL_CTX_clear_options(SSL_CTX *, uint64_t);
int SSL_CTX_set_num_tickets(SSL_CTX *, size_t);
int SSL_CTX_set_max_early_data(SSL_CTX *, uint32_t);
int SSL_CTX_set_recv_max_early_data(SSL_CTX *, uint32_t);
void SSL_CTX_set_post_handshake_auth(SSL_CTX *, int);
void SSL_CTX_set_verify(SSL_CTX *, int, qtt_verify_cb);
int SSL_CTX_use_certificate(SSL_CTX *, X509 *);
int SSL_CTX_use_PrivateKey(SSL_CTX *, EVP_PKEY *);
int SSL_CTX_check_private_key(const SSL_CTX *);
X509_STORE *SSL_CTX_get_cert_store(const SSL_CTX *);
int SSL_CTX_set_alpn_protos(SSL_CTX *, const unsigned char *, unsigned int);
void SSL_CTX_set_client_hello_cb(SSL_CTX *, qtt_hello_cb, void *);
void SSL_CTX_set_alpn_select_cb(SSL_CTX *, qtt_alpn_cb, void *);

SSL *SSL_new(SSL_CTX *);
void SSL_free(SSL *);
void SSL_set_bio(SSL *, BIO *, BIO *);
void SSL_set_connect_state(SSL *);
void SSL_set_accept_state(SSL *);
int SSL_do_handshake(SSL *);
int SSL_client_hello_get0_ext(SSL *, unsigned int, const unsigned char **, size_t *);
int SSL_get_error(const SSL *, int);
int SSL_version(const SSL *);
long SSL_get_verify_result(const SSL *);
int SSL_session_reused(const SSL *);
int SSL_get_early_data_status(const SSL *);
void SSL_get0_alpn_selected(const SSL *, const unsigned char **, unsigned int *);
X509 *SSL_get0_peer_certificate(const SSL *);
int SSL_export_keying_material(SSL *, unsigned char *, size_t, const char *, size_t,
                              const unsigned char *, size_t, int);
int SSL_write_ex(SSL *, const void *, size_t, size_t *);
int SSL_read_ex(SSL *, void *, size_t, size_t *);
int SSL_pending(const SSL *);
int SSL_get_shutdown(const SSL *);
int SSL_shutdown(SSL *);
"""

_ALPN = b"qtt-treasury/1"
_ALPN_WIRE = bytes([len(_ALPN)]) + _ALPN
_ALPN_CLIENT_EXTENSION = len(_ALPN_WIRE).to_bytes(2, "big") + _ALPN_WIRE
_EXPORTER_LABEL = b"EXPORTER-QTT-Treasury-Admission-v1"
_EXPORTER_LENGTH = 32
_TLS_1_3 = 0x0304
_MAX_DER = 16384
_MAX_CHUNK = 32768
_BIO_CAPACITY = 65536
_PROVIDER_QUERY = b"provider=default"

_SSL_CTRL_SET_SESS_CACHE_MODE = 44
_SSL_CTRL_GET_SESS_CACHE_MODE = 45
_SSL_CTRL_SET_MIN_PROTO_VERSION = 123
_SSL_CTRL_SET_MAX_PROTO_VERSION = 124
_SSL_OP_NO_TICKET = 1 << 14
_SSL_OP_IGNORE_UNEXPECTED_EOF = 1 << 7
_SSL_OP_NO_RENEGOTIATION = 1 << 30
_X509_V_FLAG_PARTIAL_CHAIN = 0x80000
_SSL_VERIFY_PEER = 1
_SSL_VERIFY_FAIL_IF_NO_PEER_CERT = 2
_ALPN_EXTENSION_TYPE = 16
_SSL_AD_NO_APPLICATION_PROTOCOL = 120
_SSL_TLSEXT_ERR_OK = 0
_SSL_TLSEXT_ERR_ALERT_FATAL = 2
_SSL_ERROR_WANT_READ = 2
_SSL_ERROR_WANT_WRITE = 3
_SSL_ERROR_ZERO_RETURN = 6
_SSL_SENT_SHUTDOWN = 1
_SSL_RECEIVED_SHUTDOWN = 2


class DedicatedTLSError(ValueError):
    """The offline TLS profile rejected the channel or its framing."""


@dataclass(frozen=True)
class TLSIdentity:
    certificate_der: bytes
    private_key_der: bytes = field(repr=False)


@dataclass(frozen=True)
class TLSPolicy:
    service_certificate_der: bytes
    proof_certificate_der: bytes
    serving_certificate_der: bytes
    active_role: str | None


def certificate_pin(certificate_der: bytes) -> bytes:
    _require(type(certificate_der) is bytes and 0 < len(certificate_der) <= _MAX_DER, "certificate size")
    return blake2b(certificate_der, digest_size=32).digest()


def _require(condition, message):
    if not condition:
        raise DedicatedTLSError(message)


class _OpenSSL:
    def __init__(self, ffi, ssl_lib, crypto_lib, resources):
        self.ffi = ffi
        self.ssl = ssl_lib
        self.crypto = crypto_lib
        self.resources = resources
        self.callbacks = []
        resources.callback(self.callbacks.clear)
        _require(crypto_lib.OPENSSL_version_major() == 3, "OpenSSL 3 required")
        self.context = self.own(crypto_lib.OSSL_LIB_CTX_new(), crypto_lib.OSSL_LIB_CTX_free)
        self.own(crypto_lib.OSSL_PROVIDER_load(self.context, b"default"), crypto_lib.OSSL_PROVIDER_unload)

    def own(self, pointer, free):
        _require(pointer != self.ffi.NULL, "OpenSSL allocation")
        self.resources.callback(free, pointer)
        return pointer

    def certificate(self, der):
        certificate_pin(der)
        ffi, crypto = self.ffi, self.crypto
        raw = ffi.new("unsigned char[]", der)
        cursor = ffi.new("const unsigned char **", raw)
        holder = ffi.new("X509 **", crypto.X509_new_ex(self.context, _PROVIDER_QUERY))
        _require(holder[0] != ffi.NULL, "OpenSSL certificate allocation")
        decoded = crypto.d2i_X509(holder, cursor, len(der))
        if holder[0] != ffi.NULL:
            self.own(holder[0], crypto.X509_free)
        _require(decoded != ffi.NULL and decoded == holder[0] and cursor[0] == raw + len(der)
                 and self.certificate_der(decoded) == der, "invalid certificate DER")
        key = crypto.X509_get0_pubkey(decoded)
        _require(key != ffi.NULL and crypto.EVP_PKEY_is_a(key, b"ED25519") == 1, "TLS certificate key type")
        return decoded

    def certificate_der(self, certificate):
        ffi, crypto = self.ffi, self.crypto
        if certificate == ffi.NULL:
            return b""
        length = crypto.i2d_X509(certificate, ffi.NULL)
        if not 0 < length <= _MAX_DER:
            return b""
        raw = ffi.new("unsigned char[]", length)
        cursor = ffi.new("unsigned char **", raw)
        if crypto.i2d_X509(certificate, cursor) != length:
            return b""
        return bytes(ffi.buffer(raw, length))

    def use_identity(self, context, identity):
        _require(type(identity) is TLSIdentity, "TLS identity")
        ffi, ssl, crypto = self.ffi, self.ssl, self.crypto
        certificate = self.certificate(identity.certificate_der)
        der = identity.private_key_der
        _require(type(der) is bytes and 0 < len(der) <= _MAX_DER, "private key size")
        raw = ffi.new("unsigned char[]", der)
        try:
            cursor = ffi.new("const unsigned char **", raw)
            key = self.own(crypto.d2i_AutoPrivateKey_ex(
                ffi.NULL, cursor, len(der), self.context, _PROVIDER_QUERY,
            ), crypto.EVP_PKEY_free)
            _require(cursor[0] == raw + len(der) and ssl.SSL_CTX_use_certificate(context, certificate) == 1
                     and ssl.SSL_CTX_use_PrivateKey(context, key) == 1
                     and ssl.SSL_CTX_check_private_key(context) == 1, "TLS identity key mismatch or invalid DER")
        finally:
            ffi.buffer(raw, len(der))[:] = bytes(len(der))

    def new_endpoint(self, identity, anchor, peer_der, *, server):
        ffi, ssl, crypto = self.ffi, self.ssl, self.crypto
        context = self.own(ssl.SSL_CTX_new_ex(self.context, _PROVIDER_QUERY, ssl.TLS_method()), ssl.SSL_CTX_free)
        for control in (_SSL_CTRL_SET_MIN_PROTO_VERSION, _SSL_CTRL_SET_MAX_PROTO_VERSION):
            _require(ssl.SSL_CTX_ctrl(context, control, _TLS_1_3, ffi.NULL) == 1, "TLS version control")
        ssl.SSL_CTX_ctrl(context, _SSL_CTRL_SET_SESS_CACHE_MODE, 0, ffi.NULL)
        options = _SSL_OP_NO_TICKET | _SSL_OP_NO_RENEGOTIATION
        _require(ssl.SSL_CTX_ctrl(context, _SSL_CTRL_GET_SESS_CACHE_MODE, 0, ffi.NULL) == 0
                 and ssl.SSL_CTX_set_options(context, options) & options == options
                 and not ssl.SSL_CTX_clear_options(context, _SSL_OP_IGNORE_UNEXPECTED_EOF)
                 & _SSL_OP_IGNORE_UNEXPECTED_EOF
                 and ssl.SSL_CTX_set_num_tickets(context, 0) == 1
                 and ssl.SSL_CTX_set_max_early_data(context, 0) == 1
                 and ssl.SSL_CTX_set_recv_max_early_data(context, 0) == 1, "TLS early data or ticket controls")
        ssl.SSL_CTX_set_post_handshake_auth(context, 0)
        store = ssl.SSL_CTX_get_cert_store(context)
        _require(store != ffi.NULL and crypto.X509_STORE_add_cert(store, anchor) == 1
                 and crypto.X509_STORE_set_flags(store, _X509_V_FLAG_PARTIAL_CHAIN) == 1, "TLS peer trust")

        @ffi.callback("qtt_verify_cb", error=0)
        def verify_peer(ok, verification):
            if not ok:
                return 0
            if crypto.X509_STORE_CTX_get_error_depth(verification) != 0:
                return 1
            certificate = crypto.X509_STORE_CTX_get0_cert(verification)
            return int(self.certificate_der(certificate) == peer_der)

        self.callbacks.append(verify_peer)
        mode = _SSL_VERIFY_PEER | (_SSL_VERIFY_FAIL_IF_NO_PEER_CERT if server else 0)
        ssl.SSL_CTX_set_verify(context, mode, verify_peer)
        if identity is not None:
            self.use_identity(context, identity)

        if server:
            @ffi.callback("qtt_hello_cb", error=0)
            def check_hello(channel, alert, argument):
                extension = ffi.new("const unsigned char **")
                length = ffi.new("size_t *")
                alert[0] = _SSL_AD_NO_APPLICATION_PROTOCOL
                return int(ssl.SSL_client_hello_get0_ext(channel, _ALPN_EXTENSION_TYPE, extension, length) == 1
                           and length[0] == len(_ALPN_CLIENT_EXTENSION)
                           and bytes(ffi.buffer(extension[0], length[0])) == _ALPN_CLIENT_EXTENSION)

            @ffi.callback("qtt_alpn_cb", error=_SSL_TLSEXT_ERR_ALERT_FATAL)
            def select_alpn(channel, output, output_length, offered, offered_length, argument):
                if offered_length != len(_ALPN_WIRE) or bytes(ffi.buffer(offered, offered_length)) != _ALPN_WIRE:
                    return _SSL_TLSEXT_ERR_ALERT_FATAL
                output[0], output_length[0] = offered + 1, len(_ALPN)
                return _SSL_TLSEXT_ERR_OK

            self.callbacks.extend((check_hello, select_alpn))
            ssl.SSL_CTX_set_client_hello_cb(context, check_hello, ffi.NULL)
            ssl.SSL_CTX_set_alpn_select_cb(context, select_alpn, ffi.NULL)
        else:
            _require(ssl.SSL_CTX_set_alpn_protos(context, _ALPN_WIRE, len(_ALPN_WIRE)) == 0, "TLS ALPN setup")

        endpoint = self.own(ssl.SSL_new(context), ssl.SSL_free)
        if server:
            ssl.SSL_set_accept_state(endpoint)
        else:
            ssl.SSL_set_connect_state(endpoint)
        return endpoint

    def channel_exporter(self, endpoint, expected_der):
        ffi, ssl = self.ffi, self.ssl
        selected = ffi.new("const unsigned char **")
        length = ffi.new("unsigned int *")
        ssl.SSL_get0_alpn_selected(endpoint, selected, length)
        _require(ssl.SSL_version(endpoint) == _TLS_1_3 and ssl.SSL_get_verify_result(endpoint) == 0
                 and ssl.SSL_session_reused(endpoint) == 0 and ssl.SSL_get_early_data_status(endpoint) == 0
                 and length[0] == len(_ALPN) and bytes(ffi.buffer(selected[0], length[0])) == _ALPN
                 and self.certificate_der(ssl.SSL_get0_peer_certificate(endpoint)) == expected_der,
                 "TLS profile or peer certificate mismatch")
        output = ffi.new("unsigned char[]", _EXPORTER_LENGTH)
        _require(ssl.SSL_export_keying_material(endpoint, output, _EXPORTER_LENGTH, _EXPORTER_LABEL,
                                              len(_EXPORTER_LABEL), ffi.NULL, 0, 0) == 1, "TLS exporter")
        return bytes(ffi.buffer(output, _EXPORTER_LENGTH))


class MemoryTLSEndpoint:
    """One authenticated endpoint. Reads require the peer's preceding write."""

    def __init__(self, pair, endpoint, bio, peer_bio, peer_pin, exporter):
        self._pair = pair
        self._endpoint = endpoint
        self._bio = bio
        self._peer_bio = peer_bio
        self._peer_pin = peer_pin
        self._exporter = exporter
        self._buffer = bytearray()
        self._read_closed = False
        self._write_closed = False
        self._application_written = 0
        self._transport_written = 0

    @property
    def peer_pin(self):
        return self._peer_pin

    @property
    def exporter(self):
        return self._exporter

    @property
    def application_written(self):
        with self._pair._lock:
            return self._application_written

    @property
    def transport_written(self):
        """TLS bytes queued by writes, including any bytes queued before a failure."""
        with self._pair._lock:
            return self._transport_written

    @property
    def input_available(self):
        """Whether bytes or clean EOF are ready to check. This does not consume input."""
        with self._pair._lock:
            if self._pair._closed:
                return False
            return bool(self._buffer or self._read_closed or self._pending())

    def _pending(self):
        api = self._pair._api
        return api.crypto.BIO_ctrl_pending(self._bio) or api.ssl.SSL_pending(self._endpoint)

    def _fail(self, message):
        self._pair.close()
        raise DedicatedTLSError(message)

    def write(self, data):
        with self._pair._lock:
            self._pair._require_open()
            if self._write_closed or type(data) is not bytes or not 0 < len(data) <= _MAX_CHUNK:
                self._fail("TLS application write limit or closed direction")
            api = self._pair._api
            before = api.crypto.BIO_ctrl_pending(self._peer_bio)
            accepted = api.ffi.new("size_t *")
            api.crypto.ERR_clear_error()
            result = api.ssl.SSL_write_ex(self._endpoint, data, len(data), accepted)
            self._transport_written += api.crypto.BIO_ctrl_pending(self._peer_bio) - before
            self._application_written += accepted[0]
            if result != 1 or accepted[0] != len(data):
                self._fail("incomplete TLS application write")
            return accepted[0]

    def _receive(self, size):
        if self._read_closed:
            if self._pending():
                self._fail("TLS input after close_notify")
            return b""
        api = self._pair._api
        output = api.ffi.new("unsigned char[]", size)
        length = api.ffi.new("size_t *")
        api.crypto.ERR_clear_error()
        result = api.ssl.SSL_read_ex(self._endpoint, output, size, length)
        if result == 1 and 0 < length[0] <= size:
            return bytes(api.ffi.buffer(output, length[0]))
        error = api.ssl.SSL_get_error(self._endpoint, result)
        if error != _SSL_ERROR_ZERO_RETURN or not api.ssl.SSL_get_shutdown(self._endpoint) & _SSL_RECEIVED_SHUTDOWN:
            self._fail("TLS input truncated, invalid, or unavailable")
        if self._pending():
            self._fail("TLS input after close_notify")
        self._read_closed = True
        return b""

    def read_exact(self, size):
        with self._pair._lock:
            self._pair._require_open()
            if type(size) is not int or not 0 <= size <= _MAX_CHUNK:
                self._fail("TLS application read limit")
            while len(self._buffer) < size:
                data = self._receive(size - len(self._buffer))
                if not data:
                    self._fail("TLS application input ended before expected length")
                self._buffer.extend(data)
            data = bytes(self._buffer[:size])
            del self._buffer[:size]
            return data

    def read_line(self, max_bytes=4096):
        with self._pair._lock:
            self._pair._require_open()
            if type(max_bytes) is not int or not 0 < max_bytes <= _MAX_CHUNK:
                self._fail("TLS line limit")
            while True:
                newline = self._buffer.find(b"\n", 0, max_bytes)
                if newline >= 0:
                    return self.read_exact(newline + 1)
                if len(self._buffer) >= max_bytes:
                    self._fail("TLS line exceeds limit")
                data = self._receive(max_bytes - len(self._buffer))
                if not data:
                    self._fail("TLS application input ended before newline")
                self._buffer.extend(data)

    def close_write(self):
        """Send one authenticated close_notify. The reverse direction stays open."""
        with self._pair._lock:
            self._pair._require_open()
            if self._write_closed:
                self._fail("duplicate TLS write shutdown")
            api = self._pair._api
            api.crypto.ERR_clear_error()
            result = api.ssl.SSL_shutdown(self._endpoint)
            if result not in (0, 1) or not api.ssl.SSL_get_shutdown(self._endpoint) & _SSL_SENT_SHUTDOWN:
                self._fail("incomplete TLS close_notify")
            self._write_closed = True

    def require_eof(self):
        """Accept only exhaustion plus an authenticated directional close_notify."""
        with self._pair._lock:
            self._pair._require_open()
            if self._buffer or self._receive(1):
                self._fail("unexpected TLS application bytes")


class MemoryTLSPair:
    """Lifetime owner for the two mutually authenticated memory endpoints."""

    def __init__(self, api, resources, client, client_bio, server, server_bio, service_pin, role_pin, exporter, role,
                 public_keys):
        self._api = api
        self._resources = resources
        self._role = role
        self._public_keys = public_keys
        self._lock = RLock()
        self._closed = False
        self.client = MemoryTLSEndpoint(self, client, client_bio, server_bio, service_pin, exporter)
        self.server = MemoryTLSEndpoint(self, server, server_bio, client_bio, role_pin, exporter)

    @property
    def role_key(self):
        return self._public_keys[1 if self._role == "proof" else 2]

    @property
    def transport_keys(self):
        return self._public_keys

    @property
    def authenticated_role(self):
        return self._role

    def _require_open(self):
        _require(not self._closed, "TLS pair closed")

    def __enter__(self):
        self._require_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                self.client._buffer.clear()
                self.server._buffer.clear()
                self._resources.close()


def open_memory_tls(ffi, ssl_lib, crypto_lib, *, policy, client_identity, service_identity):
    """Run a fresh mTLS handshake using only the configured active role pin."""
    _require(type(policy) is TLSPolicy and type(policy.active_role) is str
             and policy.active_role in ("proof", "serving"), "no active TLS role")
    ders = (policy.service_certificate_der, policy.proof_certificate_der, policy.serving_certificate_der)
    pins = tuple(certificate_pin(der) for der in ders)
    _require(len(set(pins)) == len(ders), "TLS pin policy collision")
    role_index = 1 if policy.active_role == "proof" else 2
    with ExitStack() as resources:
        api = _OpenSSL(ffi, ssl_lib, crypto_lib, resources)
        def raw_public_key(key):
            result = ffi.new("unsigned char[32]")
            size = ffi.new("size_t *", 32)
            _require(crypto_lib.EVP_PKEY_get_raw_public_key(key, result, size) == 1 and size[0] == 32,
                     "TLS role key unavailable")
            return bytes(ffi.buffer(result, 32))

        certificates = tuple(api.certificate(der) for der in ders)
        keys = tuple(crypto_lib.X509_get0_pubkey(cert) for cert in certificates)
        _require(all(crypto_lib.EVP_PKEY_eq(left, right) == 0
                     for index, left in enumerate(keys) for right in keys[index + 1:]),
                 "TLS roles must have distinct keys")
        client = api.new_endpoint(client_identity, certificates[0], ders[0], server=False)
        server = api.new_endpoint(service_identity, certificates[role_index], ders[role_index], server=True)
        client_bio = ffi.new("BIO **")
        server_bio = ffi.new("BIO **")
        _require(crypto_lib.BIO_new_bio_pair(client_bio, _BIO_CAPACITY, server_bio, _BIO_CAPACITY) == 1,
                 "TLS memory BIO pair")
        ssl_lib.SSL_set_bio(client, client_bio[0], client_bio[0])
        ssl_lib.SSL_set_bio(server, server_bio[0], server_bio[0])

        endpoints = (client, server)
        completed = set()
        for _ in range(16):
            for index, endpoint in enumerate(endpoints):
                if index in completed:
                    continue
                crypto_lib.ERR_clear_error()
                result = ssl_lib.SSL_do_handshake(endpoint)
                if result == 1:
                    completed.add(index)
                else:
                    error = ssl_lib.SSL_get_error(endpoint, result)
                    _require(error in (_SSL_ERROR_WANT_READ, _SSL_ERROR_WANT_WRITE), "mTLS handshake refused")
            if len(completed) == len(endpoints):
                break
        _require(len(completed) == len(endpoints), "bounded mTLS handshake did not complete")
        client_exporter = api.channel_exporter(client, ders[0])
        server_exporter = api.channel_exporter(server, ders[role_index])
        _require(client_exporter == server_exporter
                 and not crypto_lib.BIO_ctrl_pending(client_bio[0])
                 and not crypto_lib.BIO_ctrl_pending(server_bio[0]), "TLS handshake did not exhaust")
        pair = MemoryTLSPair(api, resources, client, client_bio[0], server, server_bio[0],
                             pins[0], pins[role_index], client_exporter, policy.active_role,
                             tuple(raw_public_key(key) for key in keys))
        pair._resources = resources.pop_all()
        return pair
