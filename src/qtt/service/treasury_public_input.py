"""Source-station rendering and vocabulary-only counting for the public L09 case."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
import re
import stat
import struct
import subprocess
import time

from ..stage1_prediction_markets.qku_computation_control_plane.errors import SourcePolicyError
from ..stage1_prediction_markets.qku_computation_control_plane.llm_gateway import LLMRedactedSourceV1
from ..stage1_prediction_markets.qku_computation_control_plane.source_policy import (
    TREASURY_DOCUMENT_SOURCE_REFS_V1,
    TREASURY_DOCUMENTS_V1,
    validate_treasury_snapshot_v1,
)


TREASURY_PUBLIC_INPUT_LIMIT_V1 = 2048
TREASURY_PUBLIC_MODEL_REVISION_V1 = "f42033d1f1cbbb6c01610ee05d33644e7a611f49"
TREASURY_PUBLIC_TOKENIZER_COMMIT_V1 = "f498f864fbc0472004ee1c3616c1188c68eb157f"
TREASURY_PUBLIC_TEMPLATE_BLAKE2B_V1 = "80129cda28fc356c5daf3928a11b004af80471320e7a60595d5b44cedbd9ddd7"

_SYSTEM = (
    "Select and cite the June reopening's published fixed spread. Quote only an approved source excerpt "
    "and its exact numeric literal. Abstain if the eligible evidence cannot support the claim."
)
_RESPONSE_CONTRACT = (
    "Return exactly one JSON object with keys disposition, claims, abstention_code. For GROUNDED, claims is "
    "a single object in an array with source_ref, source_sha256, integer start_byte, integer end_byte, text, "
    "and string numeric_quote, and abstention_code is null. For ABSTAIN, claims is empty and abstention_code "
    "is INSUFFICIENT_EVIDENCE, UNRESOLVED_CONFLICT, or TASK_OUTSIDE_SCOPE. Copy source identity, absolute "
    "coordinates, excerpt and numeric literal exactly. Output JSON only."
)
_MAX_RENDERED_BYTES = 32768
_VOCAB_FILENAME = "nemotron-f42033d1-vocab-only.gguf"
_VOCAB_BYTE_COUNT = 15785248
_VOCAB_HEADER = struct.pack("<4sIQQ", b"GGUF", 3, 0, 46)
_VOCAB_BLAKE2B_256 = "295c0521582347488b0927df4a604d0d8935ed9a3035a5be0c63513de7ba70f8"
_TOKENIZER_FILENAME = "llama-tokenize.exe"
_NATIVE_ASSET_BYTES_LIMIT = 128 * 1024 * 1024
# The CPU-only, b11459 win-x64 tokenizer and peer libraries from the reviewed publisher ZIP.
_NATIVE_ASSETS_BLAKE2B_256 = {
    "ggml-base.dll": "9be048a203fdf672cb2e6188b4ab8fef4db89ceaaf6027d254d5240bd8fc7fe3",
    "ggml-cpu-x64.dll": "d7493788bc14e02c0ea6cbfa73486efa2dd8884549495b83421b21f54f10a07b",
    "ggml.dll": "e1f578ab52b68882622f53ba05b312f965154f8fd35b5398dd7a545d3d8133f1",
    "libomp.dll": "8c9e370e9bca9b9ffb8a76501237dd5fb6159fb8fa382b8328d9898307c600b5",
    "llama-common.dll": "d9c84d3c9eb2ffdd569939f7037499eccf3a416603076a7b6a0df529da37a57f",
    "llama-tokenize.exe": "3100725f644a83f7e4d0dd537a1d3b08748a0c618a7911b0ed781462600495e7",
    "llama.dll": "01782231f164dd3b94e14a3a3c0fecdd7aba1c7a9adf663c01816073d1448485",
}


class TreasuryPublicInputRejectedV1(ValueError):
    """The exact intended bytes are unsafe, unavailable, or too long to release."""


@dataclass(frozen=True, slots=True)
class TreasuryPublicInputV1:
    rendered: bytes
    token_count: int


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise TreasuryPublicInputRejectedV1(reason)


def _require_plain_text_v1(message: str) -> None:
    _require(type(message) is str and bool(message.strip()) and "\r" not in message and "\x00" not in message
             and all(marker not in message for marker in ("<|", "|>", "<bos>", "<eos>", "<pad>", "<unk>")),
             "public message contains a template control literal or is malformed")


def _render_public_messages_v1(system: str, user: str) -> bytes:
    # The exact pinned Jinja branch for two plain-text turns, thinking and persistence off,
    # no tools, and add_generation_prompt=true. Jinja's trim calls str.strip().
    _require_plain_text_v1(system)
    _require_plain_text_v1(user)
    rendered = (f"<bos><|turn>system\n{system.strip()}<turn|>\n"
                f"<|turn>user\n{user.strip()}<turn|>\n<|turn>model\n").encode("utf-8")
    _require(len(rendered) <= _MAX_RENDERED_BYTES, "rendered public input exceeds the byte ceiling")
    return rendered


def _materialize_v1(snapshots: tuple[LLMRedactedSourceV1, ...]) -> bytes:
    _require(type(snapshots) is tuple and len(snapshots) == len(TREASURY_DOCUMENTS_V1)
             and all(type(row) is LLMRedactedSourceV1 for row in snapshots)
             and tuple(row.origin_source_ref for row in snapshots) == TREASURY_DOCUMENT_SOURCE_REFS_V1,
             "public input requires the complete ordered Treasury document set")
    _require(len({(row.input_lock_ref, row.source_epoch_refs) for row in snapshots}) == 1
             and len({row.evidence_ref for row in snapshots}) == len(snapshots),
             "public input crosses source locks or repeats a source reference")
    rows = []
    for snapshot, document in zip(snapshots, TREASURY_DOCUMENTS_V1, strict=True):
        try:
            validate_treasury_snapshot_v1(snapshot)
        except SourcePolicyError:
            raise TreasuryPublicInputRejectedV1("public source bytes or origin differ from the pinned projection") from None
        _require(snapshot.numeric_evidence is None, "private numeric evidence cannot enter the public input")
        offset = 0
        coordinates = []
        for line in snapshot.redacted_bytes.splitlines(keepends=True):
            coordinates.append((offset, offset + len(line.rstrip(b"\n"))))
            offset += len(line)
        rows.append({"line_byte_ranges": coordinates, "publisher": "U.S. Treasury", "source_locator": document.locator,
                     "source_ref": snapshot.evidence_ref, "source_sha256": snapshot.redacted_sha256,
                     "text": snapshot.redacted_bytes.decode("utf-8")})
    user = json.dumps({"advisory_task": "SUMMARIZE_EVIDENCE", "documents": rows, "response_contract": _RESPONSE_CONTRACT},
                      ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return _render_public_messages_v1(_SYSTEM, user)


def _remaining_v1(deadline_monotonic_ns: int) -> float:
    _require(type(deadline_monotonic_ns) is int, "public input requires a monotonic deadline")
    remaining = (deadline_monotonic_ns - time.monotonic_ns()) / 1_000_000_000
    _require(remaining > 0, "the public input verification deadline passed")
    return remaining


def _local_file_v1(path: Path) -> os.stat_result:
    _require(path.is_absolute() and not str(path).startswith(("\\\\", "//"))
             and path.resolve(strict=True) == path, "tokenizer asset requires a canonical local path")
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400
             and info.st_nlink == 1, "tokenizer asset is not an exclusive regular file")
    return info


def _file_identity_v1(info: os.stat_result) -> tuple[int, ...]:
    # Windows synthesizes executable permission bits in path stat but not in handle fstat.
    return (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode), info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _verify_asset_v1(path: Path, expected: str, deadline: int, *, vocabulary: bool = False) -> tuple[int, ...]:
    _require(type(expected) is str and re.fullmatch(r"[0-9a-f]{64}", expected) is not None,
             "reviewed tokenizer asset identity is unavailable")
    initial = _local_file_v1(path)
    digest = hashlib.blake2b(digest_size=32)
    limit = _VOCAB_BYTE_COUNT if vocabulary else _NATIVE_ASSET_BYTES_LIMIT
    _require(0 < initial.st_size <= limit, "tokenizer asset byte size is outside the reviewed envelope")
    identity = _file_identity_v1(initial)
    with path.open("rb", buffering=0) as stream:
        opened_identity = _file_identity_v1(os.fstat(stream.fileno()))
        # Windows path and handle stat can report different change times for the same file record.
        _require(opened_identity[:-1] == identity[:-1], "tokenizer asset changed before it was opened")
        if vocabulary:
            header = stream.read(len(_VOCAB_HEADER))
            _require(header == _VOCAB_HEADER and initial.st_size == _VOCAB_BYTE_COUNT,
                     "tokenizer companion requires the exact zero-tensor GGUF header")
            digest.update(header)
        for chunk in iter(lambda: stream.read(512 * 1024), b""):
            _remaining_v1(deadline)
            digest.update(chunk)
        _require(_file_identity_v1(os.fstat(stream.fileno())) == opened_identity and digest.hexdigest() == expected,
                 "tokenizer asset differs from its reviewed bytes")
    return identity


class _WindowsModuleV1(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("module_id", wintypes.DWORD), ("process_id", wintypes.DWORD),
        ("global_usage", wintypes.DWORD), ("process_usage", wintypes.DWORD),
        ("base", ctypes.POINTER(wintypes.BYTE)), ("base_size", wintypes.DWORD), ("module", wintypes.HMODULE),
        ("name", wintypes.WCHAR * 256), ("path", wintypes.WCHAR * 260),
    ]


def _require_tokenizer_modules_v1(process: subprocess.Popen, directory: Path, deadline: int) -> None:
    """Read the modules of our child before releasing any bytes to its stdin."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    snapshot.restype = wintypes.HANDLE
    first, next_module = kernel.Module32FirstW, kernel.Module32NextW
    first.argtypes = next_module.argtypes = (wintypes.HANDLE, ctypes.POINTER(_WindowsModuleV1))
    first.restype = next_module.restype = wintypes.BOOL
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    invalid_handle = ctypes.c_void_p(-1).value
    expected = {(name, directory / name) for name in _NATIVE_ASSETS_BLAKE2B_256}
    startup_deadline = min(deadline, time.monotonic_ns() + 5_000_000_000)
    while process.poll() is None:
        _remaining_v1(startup_deadline)
        handle = snapshot(0x8 | 0x10, process.pid)  # Native and WOW64 module tables only.
        if handle is not None and handle != invalid_handle:
            try:
                entry = _WindowsModuleV1()
                entry.size = ctypes.sizeof(entry)
                observed = set()
                loaded = first(handle, ctypes.byref(entry))
                while loaded:
                    name = entry.name.lower()
                    if name.startswith(("llama", "ggml", "libomp")):
                        observed.add((name, Path(entry.path)))
                    loaded = next_module(handle, ctypes.byref(entry))
                _require(observed <= expected, "native tokenizer loaded an unreviewed module path")
                if observed == expected:
                    return
            finally:
                close(handle)
        time.sleep(0.025)
    raise TreasuryPublicInputRejectedV1("reviewed tokenizer modules could not be observed before input release")


def _tokenize_v1(executable: Path, vocabulary: Path, rendered: bytes, deadline: int) -> tuple[int, ...]:
    windows = os.environ.get("SystemRoot")
    _require(os.name == "nt" and bool(windows) and Path(windows).is_absolute(),
             "reviewed Windows tokenizer runtime is unavailable")
    # The pinned tokenize tool parses special tokens by default. Keep its explicit no-added-BOS
    # and no-escape flags. No inherited model/cache options, user search path, or credentials.
    deadline = min(deadline, time.monotonic_ns() + 30_000_000_000)
    with subprocess.Popen(
        [str(executable), "-m", str(vocabulary), "--offline", "--stdin", "--ids", "--no-bos", "--no-escape",
         "--log-disable"],
        cwd=executable.parent,
        env={"SystemRoot": windows, "PATH": str(Path(windows) / "System32")},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as process:
        try:
            _require_tokenizer_modules_v1(process, executable.parent, deadline)
            stdout, _ = process.communicate(input=rendered, timeout=_remaining_v1(deadline))
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    _require(process.returncode == 0 and len(stdout) <= 9 * (_MAX_RENDERED_BYTES + 1),
             "exact native vocabulary-only tokenization failed")
    try:
        ids = json.loads(stdout)
    except (UnicodeError, ValueError, RecursionError):
        raise TreasuryPublicInputRejectedV1("native tokenizer output is malformed") from None
    _require(type(ids) is list and bool(ids) and all(type(token) is int and 0 <= token < 262144 for token in ids)
             and ids[0] == 2 and ids.count(2) == 1 and 1 not in ids,
             "native tokenization did not preserve the reviewed BOS and role framing")
    return tuple(ids)


def _verify_native_turns_v1(ids: tuple[int, ...]) -> None:
    # Gemma4's reviewed open-turn, close-turn and LF IDs are 105, 106 and 107.
    openings = tuple(index for index, token in enumerate(ids) if token == 105)
    closings = tuple(index for index, token in enumerate(ids) if token == 106)
    _require(len(openings) == 3 and len(closings) == 2 and openings[0] == 1
             and openings[0] < closings[0] < openings[1] < closings[1] < openings[2] == len(ids) - 3
             and tuple(ids[index:index + 3] for index in openings) == (
                 (105, 9731, 107), (105, 2364, 107), (105, 4368, 107))
             and all(ids[index:index + 2] == (106, 107) for index in closings),
             "native tokenizer did not preserve both roles and the generation marker")


@dataclass(frozen=True, slots=True)
class TreasuryPublicInputVerifierV1:
    """Fixed station composition with administrator-controlled offline native assets.

    Expected identities come from reviewed deployment configuration. Request messages
    never choose paths, executable arguments, model templates, or expected fingerprints.
    """

    native_directory: Path
    native_assets: tuple[tuple[str, str], ...]
    vocabulary: Path
    vocabulary_blake2b_256: str

    def verify_v1(self, *, snapshots: tuple[LLMRedactedSourceV1, ...],
                  deadline_monotonic_ns: int) -> TreasuryPublicInputV1:
        _remaining_v1(deadline_monotonic_ns)
        return self.verify_rendered_v1(_materialize_v1(snapshots), deadline_monotonic_ns)

    def verify_rendered_v1(self, rendered: bytes, deadline_monotonic_ns: int) -> TreasuryPublicInputV1:
        """Count already-materialized framing for an isolated control; source requests use verify_v1."""
        _remaining_v1(deadline_monotonic_ns)
        _require(type(rendered) is bytes and 0 < len(rendered) <= _MAX_RENDERED_BYTES,
                 "rendered public input is outside the byte envelope")
        turns = re.fullmatch(rb"<bos><\|turn>system\n(.*?)<turn\|>\n<\|turn>user\n(.*?)<turn\|>\n<\|turn>model\n",
                             rendered, re.DOTALL)
        _require(turns is not None, "rendered public input does not have the reviewed turn framing")
        try:
            for turn in turns.groups():
                message = turn.decode("utf-8")
                _require_plain_text_v1(message)
                _require(message == message.strip(), "rendered public input contains untrimmed turn text")
        except UnicodeError:
            raise TreasuryPublicInputRejectedV1("rendered public input is not UTF-8") from None
        try:
            executable = self.native_directory / _TOKENIZER_FILENAME
            names = tuple(name for name, _ in self.native_assets)
            _require(self.vocabulary.name == _VOCAB_FILENAME
                     and self.vocabulary_blake2b_256 == _VOCAB_BLAKE2B_256
                     and type(self.native_assets) is tuple and len(names) == len(_NATIVE_ASSETS_BLAKE2B_256)
                     and dict(self.native_assets) == _NATIVE_ASSETS_BLAKE2B_256,
                     "reviewed native tokenizer dependency inventory is unavailable")
            _require({path.name for path in self.native_directory.iterdir()} == set(names),
                     "native tokenizer directory contains unreviewed or missing files")
            identities = {self.native_directory / name: _verify_asset_v1(
                self.native_directory / name, expected, deadline_monotonic_ns,
            ) for name, expected in self.native_assets}
            identities[self.vocabulary] = _verify_asset_v1(
                self.vocabulary, self.vocabulary_blake2b_256, deadline_monotonic_ns, vocabulary=True,
            )
            ids = _tokenize_v1(executable, self.vocabulary, rendered, deadline_monotonic_ns)
            _verify_native_turns_v1(ids)
            _require(all(_file_identity_v1(_local_file_v1(path)) == identity for path, identity in identities.items()),
                     "reviewed tokenizer assets changed during tokenization")
            _require({path.name for path in self.native_directory.iterdir()} == set(names),
                     "native tokenizer dependency inventory changed during tokenization")
        except (OSError, subprocess.SubprocessError, TypeError, AttributeError):
            raise TreasuryPublicInputRejectedV1("reviewed offline tokenizer is unavailable") from None
        _remaining_v1(deadline_monotonic_ns)
        _require(len(ids) <= TREASURY_PUBLIC_INPUT_LIMIT_V1, "rendered public input exceeds 2048 native tokens")
        return TreasuryPublicInputV1(rendered=rendered, token_count=len(ids))
