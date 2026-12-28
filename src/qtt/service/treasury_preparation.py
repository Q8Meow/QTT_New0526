"""One disabled bottomA preparation. No exchange, general command or model route.

Windows imports this module. The isolated Linux entry accepts only the two
fixed roles below, deployed with the standalone receiver in a locked release.
"""

from contextlib import contextmanager
from hashlib import blake2b
import os
from pathlib import Path
import stat
import sys
import threading
import time

if __package__:
    from . import treasury_receiver as wire


_COMMAND = "qtt-l09-prepare-proof"
_PROXY = "qtt-l09-proof"
_RECEIVER = "qtt-l09-rehearsal"
_SOCKET = "/run/qtt-l09-prepare-hello.sock"
_TIMEOUT_NS = 10_000_000_000


def _guard(valid):
    if not valid:
        raise ValueError("PREPARATION_TRANSPORT_REFUSED")


def _proof_argv_v1(station):
    from .treasury_receiver_authority import _ssh_argv

    # Reuse the pinned endpoint, executable and network policy. The transport
    # identity is separate from both management and the later exchange.
    command = _ssh_argv(station, os.environ.get("SystemRoot"))
    _guard(command[-4:-2] == ("-i", str(station / "ssh-identity")))
    return (*command[:-4], "-o", "PreferredAuthentications=publickey",
            "-o", "ControlPath=none", "-o", "ProxyCommand=none", "-o", "PermitLocalCommand=no",
            "-o", "ForwardX11=no", "-o", "NumberOfPasswordPrompts=0",
            "-i", str(station / "proof-identity"), _PROXY + "@bottomA", _COMMAND)


class _ProofChannel:
    def __init__(self, process, deadline, wait_reason, check):
        self.process, self.deadline = process, deadline
        self.wait_reason, self.check = wait_reason, check
        self.phase = "fresh"

    def _current(self, limit):
        _guard(not self.wait_reason() and time.monotonic_ns() < limit)

    def _exchange(self, data, before_write):
        # Run the potentially blocking pipe I/O on the owning worker. A
        # watchdog kills the one pinned child on cancellation or timeout.
        _guard(type(data) is bytes and 0 < len(data) < wire.FRAME_LIMIT and b"\n" not in data)
        done = threading.Event()
        failed = threading.Event()
        limit = min(self.deadline, time.monotonic_ns() + _TIMEOUT_NS)
        child = self.process

        def watch():
            try:
                while not done.wait(0.02):
                    self._current(limit)
            except BaseException:
                failed.set()
                if child.poll() is None:
                    child.kill()

        self.check()
        self._current(limit)
        watcher = threading.Thread(target=watch, name="QTT-proof-deadline", daemon=True)
        watcher.start()
        try:
            if before_write is not None:
                # Controller serializes the final grant against withdrawal.
                before_write()
            self._current(limit)
            wire._write_line(child.stdin, data)
            if before_write is not None:
                child.stdin.close()
            reply = wire._read_line(child.stdout)
            if before_write is not None:
                _guard(child.stdout.read(1) == b"" and child.wait(timeout=1) == 0)
            self.check()
        finally:
            done.set()
            watcher.join(timeout=1)
        _guard(not failed.is_set() and not watcher.is_alive())
        self._current(limit)
        return reply

    def challenge_v1(self, intent_wire):
        _guard(self.phase == "fresh")
        self.phase = "closed"
        reply = self._exchange(intent_wire, None)
        self.phase = "challenged"
        return reply

    def submit_v1(self, proof_wire, *, before_write):
        _guard(self.phase == "challenged" and callable(before_write))
        self.phase = "closed"
        return self._exchange(proof_wire, before_write)


@contextmanager
def open_preparation_v1(root, *, deadline_ns=None, wait_reason=lambda: None):
    """Hold transport files against replacement until the child has exited."""
    from .owner_source_use_windows import (
        _check_acl_v1, _check_principal_v1, _object_state_v1, _observe_acl_v1,
        _observe_principal_v1, _open_control_object_v1, _require_native_root_v1,
    )

    _require_native_root_v1(root)
    now = time.monotonic_ns()
    _guard(deadline_ns is None or type(deadline_ns) is int)
    deadline = min(now + wire._WINDOW_NS, deadline_ns if deadline_ns is not None else now + wire._WINDOW_NS)
    api, sid = root.api, root.sid
    station = root.control_path / "l09-station-rehearsal"
    pins, held = [], []

    def check():
        _require_native_root_v1(root)
        _guard(root.enrollment.root_state == "ACTIVE" and root.enrollment.approval_sid == sid
               and _check_principal_v1(_observe_principal_v1(api)) == sid)
        for handle, original, path, directory in pins:
            _guard(_object_state_v1(api, handle, path, directory) == original)
            _check_acl_v1(_observe_acl_v1(api, handle), sid, directory)

    try:
        for path in (station, station / "known_hosts", station / "proof-identity"):
            handle, state = _open_control_object_v1(api, path, path == station, sid, held)
            _guard(path == station or 0 < state[3] <= 8192)
            pins.append((handle, state, path, path == station))
        check()
        command = _proof_argv_v1(station)
        _guard(not wait_reason() and time.monotonic_ns() < deadline)
        child = wire._spawn(command)
        try:
            yield _ProofChannel(child, deadline, wait_reason, check)
            check()
        finally:
            try:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=1)
            finally:
                child.stdin.close()
                child.stdout.close()
    finally:
        _guard(all([api.kernel.CloseHandle(handle) for handle in reversed(held)]))


def _release_v1():
    """Both entries are part of the release that the owner authorizes."""
    here = Path(__file__)
    directory = here.parent
    _guard(here == Path("/opt/qtt/l09-station-rehearsal/prepare-releases") / directory.name /
           "treasury_preparation.py" and here.resolve(strict=True) == here)
    for parent in here.parents:
        state = parent.lstat()
        _guard(stat.S_ISDIR(state.st_mode) and state.st_uid == state.st_gid == 0 and not state.st_mode & 0o022)
    names = ("treasury_preparation.py", "treasury_receiver.py")
    _guard(sorted(file.name for file in directory.iterdir()) == list(names))
    digest = blake2b(b"QTT/L09/PREPARE/RELEASE/V1\0", digest_size=32)
    for name in names:
        file = directory / name
        with os.fdopen(os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC), "rb") as stream:
            state = os.fstat(stream.fileno())
            _guard(stat.S_ISREG(state.st_mode) and state.st_uid == state.st_gid == 0 and state.st_nlink == 1
                   and stat.S_IMODE(state.st_mode) == 0o444 and 0 < state.st_size <= 1_048_576)
            data = stream.read(state.st_size + 1)
            after = file.lstat()
            _guard(len(data) == state.st_size and os.path.samestat(state, after)
                   and state.st_ctime_ns == after.st_ctime_ns)
            digest.update(name.encode("ascii") + b"\0" + blake2b(data, digest_size=32).digest())
    _guard(directory.name == digest.hexdigest())
    return directory


def _proof_route_v1(env):
    _guard({k for k in env if k.startswith("SSH_")} == {"SSH_ORIGINAL_COMMAND", "SSH_CONNECTION", "SSH_CLIENT"}
           and env["SSH_ORIGINAL_COMMAND"] == _COMMAND)
    source, port, target, server = env["SSH_CONNECTION"].split()
    _guard((source, target, server) == ("10.250.0.1", "10.250.0.2", "22")
           and env["SSH_CLIENT"].split() == [source, port, server]
           and 0 < len(port) <= 5 and port.isascii() and port.isdecimal() and 1 <= int(port) <= 65535)


def _relay_frames_v1(stdin, stdout, local_in, local_out, finish):
    # Two bounded lines in each direction. Do not forward the final line
    # until end of input proves there is no third command.
    def line(stream):
        data = stream.readline(4097)
        _guard(1 < len(data) <= 4096 and data.endswith(b"\n"))
        return data

    def transfer(stream, data):
        _guard(stream.write(data) == len(data))
        stream.flush()

    transfer(local_out, line(stdin))
    transfer(stdout, line(local_in))
    proof = line(stdin)
    _guard(stdin.read(1) == b"")
    transfer(local_out, proof)
    finish()
    result = line(local_in)
    _guard(local_in.read(1) == b"")
    transfer(stdout, result)


def _relay_v1():
    import socket

    _proof_route_v1(os.environ)
    for fd in (0, 1):
        mode = os.fstat(fd).st_mode
        _guard(stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode))
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(60)
        client.connect(_SOCKET)
        with client.makefile("rb") as incoming, client.makefile("wb") as outgoing:
            _relay_frames_v1(sys.stdin.buffer, sys.stdout.buffer, incoming, outgoing,
                             lambda: client.shutdown(socket.SHUT_WR))


def _local_gate_v1(directory):
    import pwd
    import socket
    import struct

    _guard(os.environ.get("LISTEN_PID") == str(os.getpid()) and os.environ.get("LISTEN_FDS") == "1"
           and not any(k.startswith("SSH_") for k in os.environ))
    # Only a system manager listener, never a TCP service or an SSH child.
    with socket.socket(fileno=3) as listener:
        _guard(listener.family == socket.AF_UNIX and listener.type == socket.SOCK_STREAM
               and listener.getsockname() == _SOCKET and listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN))
        client, _ = listener.accept()
    with client:
        _, uid, gid = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        proxy = pwd.getpwnam(_PROXY)
        _guard(uid == proxy.pw_uid != 0 and gid == proxy.pw_gid != 0 and uid != os.geteuid())
        client.settimeout(60)
        sys.path.insert(0, str(directory))
        try:
            import treasury_receiver as receiver
            _guard(Path(receiver.__file__) == directory / "treasury_receiver.py")
            with client.makefile("rb") as incoming, client.makefile("wb") as outgoing:
                receiver.serve_station_prepare_hello_v1(directory.name, incoming, outgoing)
        finally:
            sys.path.pop(0)


def _entry_v1():
    import grp
    import pwd
    import signal

    _guard(sys.platform == "linux" and sys.executable == "/usr/bin/python3"
           and sys.flags.isolated and sys.dont_write_bytecode and len(sys.argv) == 2
           and sys.argv[1] in ("proof", "gate") and not any(os.isatty(fd) for fd in (0, 1, 2))
           and os.uname().nodename.split(".", 1)[0].lower() == "edgexpert-7aa9")
    _guard(not any(k.startswith(("LD_", "DYLD_", "PYTHON", "BASH_FUNC_")) or k in {
        "ENV", "BASH_ENV", "GCONV_PATH", "GLIBC_TUNABLES", "LOCPATH", "NLSPATH", "LIBPATH", "SHLIB_PATH",
        "CDPATH", "IFS", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY"} for k in os.environ))
    role = _PROXY if sys.argv[1] == "proof" else _RECEIVER
    identity = pwd.getpwnam(role)
    _guard(os.getuid() == os.geteuid() == identity.pw_uid != 0
           and os.getgid() == os.getegid() == identity.pw_gid != 0
           and grp.getgrgid(identity.pw_gid).gr_name == role
           and set(os.getgroups()) <= {identity.pw_gid})
    signal.alarm(70)
    directory = _release_v1()
    if role == _PROXY:
        _relay_v1()
    else:
        _local_gate_v1(directory)


if __name__ == "__main__":
    try:
        _entry_v1()
    except Exception:
        raise SystemExit(1) from None
