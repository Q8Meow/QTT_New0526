"""Owner-gated, inert acquisition storage. The only artifact input is a bytes chunk."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from time import monotonic, sleep
from uuid import uuid4

from .errors import AuthorityDeniedError, ComputationControlPlaneError, PersistenceContractError, ReasonCode
from .llm_model_intelligence import (
    LLMCandidateModelCardV1,
    LLMModelEvidenceEnvelopeV1,
    LLMModelEvidencePurposeV1,
    LLMModelIntelligenceControlPlaneV1,
)
from .serialization import deterministic_json
from .sqlite_reference import SQLiteReferenceAdapterV1, _OfflineLLMStoreProfileV1


_DIRECTORY = ".qtt-llm-quarantine-v1"
_DATABASE = "quarantine.sqlite3"
_JOURNAL = _DATABASE + "-journal"
_CHUNK_BYTES = 4 * 1024 * 1024
_MAX_BYTES = 2**63 - 1
_SCHEMA_VERSION = 1
_REPOSITORY = Path(__file__).resolve().parents[4]


def _require(condition: bool, reason: ReasonCode, message: str) -> None:
    if not condition:
        raise AuthorityDeniedError(reason, message)


def _identity(value: object) -> bool:
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@+-]{0,191}", value) is not None


def _digest(value: object) -> bool:
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _byte_limit(value: object) -> bool:
    return type(value) is int and 0 < value <= _MAX_BYTES


def _hash_json(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class LLMArtifactStoreBindingV1:
    store_id: str
    destination: str
    host_id: str
    storage_identity: str
    model_enrollment_id: str
    model_custody_id: str
    max_bytes: int


@dataclass(frozen=True, slots=True)
class LLMArtifactAcquisitionPolicyV1:
    grant_id: str
    candidate_id: str
    revision: str
    artifact_sha256: str
    total_bytes: int
    source_id: str
    source_rights_ref: str
    source_batch_ref: str
    source_document_sha256: str
    quarantine_rights_ref: str
    license_ref: str
    supply_chain_review_ref: str
    store_id: str
    destination: str
    host_id: str
    budget_id: str
    budget_bytes: int
    operation: str = "APPEND_AND_SEAL_QUARANTINE"
    permitted_use: str = "ISOLATED_RESEARCH_QUARANTINE"


@dataclass(frozen=True, slots=True)
class LLMArtifactGateAV1:
    policy: LLMArtifactAcquisitionPolicyV1
    evidence: LLMModelEvidenceEnvelopeV1


@dataclass(frozen=True, slots=True)
class LLMArtifactRollbackV1:
    rollback_id: str
    policy: LLMArtifactAcquisitionPolicyV1
    evidence: LLMModelEvidenceEnvelopeV1


@dataclass(frozen=True, slots=True)
class LLMArtifactWriteReceiptV1:
    store_id: str
    grant_id: str
    offset: int
    byte_count: int
    chunk_sha256: str


@dataclass(frozen=True, slots=True)
class LLMArtifactIntegrityReceiptV1:
    candidate_id: str
    revision: str
    artifact_sha256: str
    byte_count: int


@dataclass(frozen=True, slots=True)
class LLMArtifactQuarantineReceiptV1:
    store_id: str
    grant_id: str
    integrity: LLMArtifactIntegrityReceiptV1
    gate_a_sha256: str
    state: str = "SEALED_INERT_QUARANTINE"

    @property
    def quarantine_ref(self) -> str:
        return "LP07-QUARANTINE:" + _hash_json(asdict(self))


@dataclass(frozen=True, slots=True)
class LLMArtifactRollbackReceiptV1:
    store_id: str
    grant_id: str
    rollback_id: str
    removed_bytes: int


def _destination_paths(destination: Path) -> tuple[Path, ...]:
    _require(
        type(destination) is type(Path()) and destination.is_absolute()
        and destination != Path(destination.anchor) and ".." not in destination.parts
        and not destination.is_relative_to(_REPOSITORY)
        and (os.name != "nt" or (
            not destination.anchor.startswith("\\") and ":" not in str(destination)[2:]
            and not os.path.isreserved(str(destination)[3:])
        )),
        ReasonCode.PATH_UNSAFE, "quarantine requires a canonical, external local directory",
    )
    return (*reversed(destination.parents), destination)


def _path_identity(path: Path, directory: bool) -> tuple[int, int]:
    info = path.lstat()
    _require(
        not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        and (stat.S_ISDIR(info.st_mode) if directory else
             stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
        ReasonCode.PATH_UNSAFE, "quarantine path contains a link or unexpected object",
    )
    return info.st_dev, info.st_ino


def _acquire_posix_lease(descriptor: int) -> None:
    import fcntl

    deadline = monotonic() + 10
    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            _require(monotonic() < deadline, ReasonCode.IDEMPOTENCY_IN_PROGRESS,
                     "another quarantine transaction holds the store lease")
            sleep(0.01)


@contextmanager
def _pin_paths(paths: tuple[Path, ...], *, files: tuple[Path, ...] = ()):
    """Keep Windows objects pinned through SQLite I/O without an owner-authenticator dependency."""
    descriptor = None
    try:
        if os.name == "nt":
            from .persistence import _EvidenceBoundStoreV1

            # Provisioning also pins the newly created directory by itself while
            # retaining the outer parent pins. Keep the caller's observation shape.
            full_chain = (*reversed(paths[0].parents), paths[0]) if len(paths) == 1 else paths
            with _EvidenceBoundStoreV1._pin_quarantine_sqlite_objects_v1(full_chain, files=files) as observe:
                if files:
                    yield observe
                else:
                    yield lambda: observe()[-len(paths):]
            return
        if files:
            # The dedicated namespace is owner-only. Hold the existing journal inode
            # across SQLite's open, recovery, and close.
            descriptor = os.open(files[-1], os.O_RDONLY | os.O_NOFOLLOW)
            info = os.fstat(descriptor)
            _require((info.st_dev, info.st_ino) == _path_identity(files[-1], False),
                     ReasonCode.PATH_UNSAFE, "quarantine journal changed during open")
            _acquire_posix_lease(descriptor)

        def observe() -> tuple[tuple[int, int], ...]:
            return tuple(_path_identity(path, path not in files) for path in (*paths, *files))

        if not files:
            yield observe
            return
        from .persistence import _QuarantineStoragePinsV1

        proof = _QuarantineStoragePinsV1._issue_quarantine_storage_pins_v1(files, observe)
        try:
            yield proof
        finally:
            proof._expire_quarantine_storage_pins_v1()
    except (OSError, RuntimeError) as exc:
        raise PersistenceContractError(
            ReasonCode.PERSISTENCE_UNAVAILABLE, "quarantine object custody could not be proved",
        ) from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _check_destination(paths: tuple[Path, ...]) -> None:
    _require(paths[-1].resolve(strict=True) == paths[-1]
             and not any(os.path.lexists(path / ".git") for path in paths),
             ReasonCode.PATH_UNSAFE, "quarantine destination is redirected or inside a repository")
    if os.name == "posix":
        # Other principals must not be able to replace an ancestor entry.
        for parent, child in zip(paths, paths[1:]):
            info = parent.stat()
            _require(not info.st_mode & 0o022 or (
                info.st_mode & stat.S_ISVTX and child.stat().st_uid == os.geteuid()
            ), ReasonCode.PATH_UNSAFE, "quarantine has a writable ancestor")


_SCHEMA = (
    "CREATE TABLE store (nonce TEXT NOT NULL, binding TEXT NOT NULL)",
    "CREATE TABLE budget (id TEXT PRIMARY KEY, byte_limit INTEGER NOT NULL, used_bytes INTEGER NOT NULL)",
    """CREATE TABLE acquisition (
        id TEXT PRIMARY KEY, scope_hash TEXT NOT NULL, candidate_id TEXT NOT NULL,
        revision TEXT NOT NULL, artifact_sha256 TEXT NOT NULL,
        budget_id TEXT NOT NULL REFERENCES budget(id), stored_bytes INTEGER NOT NULL,
        sealed_gate TEXT, rollback_id TEXT UNIQUE)""",
    """CREATE UNIQUE INDEX active_artifact ON acquisition (candidate_id, revision, artifact_sha256)
        WHERE rollback_id IS NULL""",
    """CREATE TABLE chunk (
        grant_id TEXT NOT NULL REFERENCES acquisition(id), start_offset INTEGER NOT NULL,
        data BLOB NOT NULL, PRIMARY KEY (grant_id, start_offset)) WITHOUT ROWID""",
)


def _binding_id(binding: LLMArtifactStoreBindingV1, nonce: str) -> str:
    fields = asdict(binding)
    del fields["store_id"]
    return _hash_json(("LLMArtifactStoreBindingV1", nonce, fields))


class LLMArtifactManagerV1:
    """Open a separately provisioned external store with pinned model and owner trust."""

    def __init__(self, binding: LLMArtifactStoreBindingV1, control_plane: LLMModelIntelligenceControlPlaneV1) -> None:
        _require(type(binding) is LLMArtifactStoreBindingV1 and
                 type(control_plane) is LLMModelIntelligenceControlPlaneV1
                 and _digest(binding.store_id) and _digest(binding.storage_identity)
                 and type(binding.destination) is str and _identity(binding.host_id)
                 and _byte_limit(binding.max_bytes) and binding.model_enrollment_id == control_plane.enrollment_id
                 and binding.model_custody_id == control_plane.custody_id,
                 ReasonCode.EVIDENCE_STORE_ISOLATION_INVALID, "exact quarantine enrollment is required")
        self._binding = binding
        self._control = control_plane

    @property
    def binding(self) -> LLMArtifactStoreBindingV1:
        return self._binding

    @classmethod
    def provision_v1(cls, destination: Path, *, host_id: str, max_bytes: int,
                     control_plane: LLMModelIntelligenceControlPlaneV1) -> LLMArtifactManagerV1:
        """Create one empty store under an externally selected owner-managed directory."""
        _require(type(control_plane) is LLMModelIntelligenceControlPlaneV1
                 and _identity(host_id) and _byte_limit(max_bytes),
                 ReasonCode.INVALID_CONTRACT, "quarantine enrollment is incomplete")
        parents = _destination_paths(destination)
        directory = destination / _DIRECTORY
        files = (directory / _DATABASE, directory / _JOURNAL)
        try:
            with _pin_paths(parents) as observe_parents:
                observe_parents()
                _check_destination(parents)
                directory.mkdir(mode=0o700)
                with _pin_paths((directory,)) as observe_directory:
                    observe_directory()
                    for path in files:
                        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                    with _pin_paths((*parents, directory), files=files) as pins:
                        pinned_identity = pins()
                        storage_identity = _hash_json(pinned_identity)
                        nonce = uuid4().hex
                        binding = LLMArtifactStoreBindingV1(
                            "", str(destination), host_id, storage_identity,
                            control_plane.enrollment_id, control_plane.custody_id, max_bytes,
                        )
                        binding = replace(binding, store_id=_binding_id(binding, nonce))
                        with SQLiteReferenceAdapterV1._offline_llm_store_v1(
                            pins, _OfflineLLMStoreProfileV1.ARTIFACT_WRITE, pinned_identity=pinned_identity,
                        ) as connection:
                            connection.execute("BEGIN IMMEDIATE")
                            for statement in _SCHEMA:
                                connection.execute(statement)
                            connection.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")
                            connection.execute("INSERT INTO store VALUES (?, ?)", (nonce, _hash_json(asdict(binding))))
        except OSError as exc:
            raise PersistenceContractError(ReasonCode.PERSISTENCE_UNAVAILABLE,
                                           "quarantine provisioning did not complete") from exc
        return cls(binding, control_plane)

    @contextmanager
    def _transaction(self, confirm_current: Callable[[], object] | None = None):
        binding = self._binding
        parents = _destination_paths(Path(binding.destination))
        directory = parents[-1] / _DIRECTORY
        files = (directory / _DATABASE, directory / _JOURNAL)
        try:
            with _pin_paths((*parents, directory), files=files) as pins:
                _check_destination(parents)
                pinned_identity = pins()
                _require(_hash_json(pinned_identity) == binding.storage_identity,
                         ReasonCode.EVIDENCE_STORE_ISOLATION_INVALID, "quarantine objects changed")
                _require(set(directory.iterdir()) == set(files)
                         and (os.name != "posix" or all(
                             path.stat().st_uid == os.geteuid() and not path.stat().st_mode & 0o077
                             for path in (directory, *files)
                         )), ReasonCode.PATH_UNSAFE, "quarantine namespace is not private")
                read_only = confirm_current is None
                profile = (_OfflineLLMStoreProfileV1.ARTIFACT_READ if read_only else
                           _OfflineLLMStoreProfileV1.ARTIFACT_WRITE)
                with SQLiteReferenceAdapterV1._offline_llm_store_v1(
                    pins, profile, pinned_identity=pinned_identity,
                ) as connection:
                    connection.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
                    _require(connection.execute("PRAGMA user_version").fetchone() == (_SCHEMA_VERSION,),
                             ReasonCode.SCHEMA_MISMATCH, "quarantine store lacks the signed-seal format")
                    rows = connection.execute("SELECT nonce, binding FROM store LIMIT 2").fetchall()
                    _require(len(rows) == 1, ReasonCode.EVIDENCE_STORE_ISOLATION_INVALID,
                             "quarantine has no unique enrollment")
                    (nonce, stored_binding), = rows
                    _require(stored_binding == _hash_json(asdict(binding)) and
                             _binding_id(binding, nonce) == binding.store_id,
                             ReasonCode.EVIDENCE_STORE_ISOLATION_INVALID, "quarantine enrollment changed")
                    yield connection
                    _require(_hash_json(pins()) == binding.storage_identity,
                             ReasonCode.EVIDENCE_STORE_ISOLATION_INVALID, "quarantine objects changed")
                    if confirm_current is not None:
                        confirm_current()
        except OSError as exc:
            raise PersistenceContractError(ReasonCode.PERSISTENCE_UNAVAILABLE,
                                           "quarantine transaction did not complete") from exc

    def _policy(self, policy: LLMArtifactAcquisitionPolicyV1) -> dict:
        binding = self._binding
        _require(
            type(policy) is LLMArtifactAcquisitionPolicyV1
            and all(_identity(value) for value in (
                policy.grant_id, policy.candidate_id, policy.revision, policy.host_id,
                policy.source_id, policy.source_rights_ref, policy.source_batch_ref, policy.quarantine_rights_ref,
                policy.license_ref, policy.supply_chain_review_ref, policy.budget_id,
            ))
            and _digest(policy.artifact_sha256) and _digest(policy.source_document_sha256) and _digest(policy.store_id)
            and type(policy.destination) is str and type(policy.operation) is str and type(policy.permitted_use) is str
            and (policy.store_id, policy.destination, policy.host_id) ==
                (binding.store_id, binding.destination, binding.host_id)
            and _byte_limit(policy.total_bytes) and _byte_limit(policy.budget_bytes)
            and policy.total_bytes <= policy.budget_bytes <= binding.max_bytes
            and (policy.operation, policy.permitted_use) ==
                ("APPEND_AND_SEAL_QUARANTINE", "ISOLATED_RESEARCH_QUARANTINE"),
            ReasonCode.EVIDENCE_GRANT_INVALID, "acquisition grant is outside the exact quarantine scope",
        )
        return asdict(policy)

    def _authorize_gate(self, gate: LLMArtifactGateAV1) -> tuple[LLMArtifactAcquisitionPolicyV1, str]:
        _require(type(gate) is LLMArtifactGateAV1, ReasonCode.EVIDENCE_GRANT_INVALID,
                 "signed Gate A acquisition is required")
        policy = gate.policy
        payload = self._policy(policy)
        now = datetime.now(UTC)
        self._control.verify_artifact_owner_evidence_v1(
            payload, gate.evidence, purpose=LLMModelEvidencePurposeV1.ARTIFACT_GATE_A,
            scope=self._binding.host_id, evaluated_at=now,
        )
        candidate = self._control.require_acquisition_candidate_v1(
            policy.candidate_id, policy.revision, policy.artifact_sha256, evaluated_at=now,
        )
        _require(
            type(candidate) is LLMCandidateModelCardV1
            and (candidate.candidate_id, candidate.facts.revision, candidate.facts.artifact_sha256,
                 candidate.facts.artifact_bytes, candidate.source_id, candidate.source_rights_ref,
                 candidate.source_batch_ref, candidate.facts.source_document_sha256,
                 candidate.facts.quarantine_rights_ref, candidate.facts.license_ref, candidate.facts.supply_chain_review_ref)
            == (policy.candidate_id, policy.revision, policy.artifact_sha256, policy.total_bytes,
                policy.source_id, policy.source_rights_ref, policy.source_batch_ref, policy.source_document_sha256,
                policy.quarantine_rights_ref, policy.license_ref, policy.supply_chain_review_ref),
            ReasonCode.SOURCE_RIGHTS_BLOCKED, "acquisition grant and independently admitted source differ",
        )
        _require(datetime.now(UTC) < min(gate.evidence.expires_at, candidate.expires_at),
                 ReasonCode.DEADLINE_EXCEEDED, "acquisition or retention proof expired")
        return policy, _hash_json(payload)

    def _retained_gate(self, proof: str, grant_id: str, scope_hash: str) -> LLMArtifactGateAV1:
        _require(type(proof) is str and 0 < len(proof) <= 262_144,
                 ReasonCode.EVIDENCE_GRANT_INVALID, "quarantine has no retained Gate A proof")
        try:
            body = json.loads(proof)
            evidence = body["evidence"]
            evidence["purpose"] = LLMModelEvidencePurposeV1(evidence["purpose"])
            gate = LLMArtifactGateAV1(
                LLMArtifactAcquisitionPolicyV1(**body["policy"]), LLMModelEvidenceEnvelopeV1(**evidence),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise AuthorityDeniedError(ReasonCode.EVIDENCE_GRANT_INVALID,
                                       "retained quarantine authorization is malformed") from exc
        _require(deterministic_json(gate) == proof,
                 ReasonCode.EVIDENCE_GRANT_INVALID, "retained quarantine authorization is not canonical")
        policy, retained_hash = self._authorize_gate(gate)
        _require((policy.grant_id, retained_hash) == (grant_id, scope_hash),
                 ReasonCode.EVIDENCE_GRANT_INVALID, "retained quarantine authorization differs from the ledger")
        return gate

    @staticmethod
    def _acquisition(connection, policy: LLMArtifactAcquisitionPolicyV1, scope_hash: str):
        row = connection.execute(
            "SELECT scope_hash, stored_bytes, sealed_gate, rollback_id FROM acquisition WHERE id=?",
            (policy.grant_id,),
        ).fetchone()
        _require(row is None or row[0] == scope_hash,
                 ReasonCode.IDEMPOTENCY_CONFLICT, "grant id was used for a different acquisition")
        return row

    def append_v1(self, gate: LLMArtifactGateAV1, *, offset: int, data: bytes) -> LLMArtifactWriteReceiptV1:
        _require(type(offset) is int and 0 <= offset <= _MAX_BYTES
                 and type(data) is bytes and 0 < len(data) <= _CHUNK_BYTES,
                 ReasonCode.INVALID_CONTRACT, "quarantine requires an exact offset and a bounded bytes chunk")
        with self._transaction(lambda: self._authorize_gate(gate)) as connection:
            policy, scope_hash = self._authorize_gate(gate)
            row = self._acquisition(connection, policy, scope_hash)
            stored = 0 if row is None else row[1]
            _require(row is None or row[3] is None, ReasonCode.REVERSAL_INVALID, "acquisition was rolled back")
            receipt = LLMArtifactWriteReceiptV1(self._binding.store_id, policy.grant_id,
                                               offset, len(data), sha256(data).hexdigest())
            if offset < stored:
                prior = connection.execute("SELECT data FROM chunk WHERE grant_id=? AND start_offset=?",
                                           (policy.grant_id, offset)).fetchone()
                _require(prior == (data,), ReasonCode.IDEMPOTENCY_CONFLICT, "resumed chunk differs from committed bytes")
                return receipt
            _require(offset == stored and offset + len(data) <= policy.total_bytes
                     and (row is None or not row[2]),
                     ReasonCode.INPUT_SCOPE_MISMATCH, "chunk exceeds quarantine coverage or starts at a gap")
            existing = connection.execute(
                """SELECT id FROM acquisition WHERE candidate_id=? AND revision=? AND artifact_sha256=?
                   AND rollback_id IS NULL""",
                (policy.candidate_id, policy.revision, policy.artifact_sha256),
            ).fetchone()
            _require(existing in (None, (policy.grant_id,)), ReasonCode.IDEMPOTENCY_CONFLICT,
                     "artifact already has a different acquisition grant")
            connection.execute("INSERT OR IGNORE INTO budget VALUES (?, ?, 0)", (policy.budget_id, policy.budget_bytes))
            limit, used = connection.execute("SELECT byte_limit, used_bytes FROM budget WHERE id=?",
                                             (policy.budget_id,)).fetchone()
            total_used, = connection.execute("SELECT SUM(used_bytes) FROM budget").fetchone()
            _require(limit == policy.budget_bytes and used + len(data) <= limit
                     and total_used + len(data) <= self._binding.max_bytes,
                     ReasonCode.BUDGET_EXCEEDED, "cumulative quarantine budget would be exceeded")
            if row is None:
                connection.execute("INSERT INTO acquisition VALUES (?, ?, ?, ?, ?, ?, 0, NULL, NULL)",
                                   (policy.grant_id, scope_hash, policy.candidate_id, policy.revision,
                                    policy.artifact_sha256, policy.budget_id))
            connection.execute("INSERT INTO chunk VALUES (?, ?, ?)", (policy.grant_id, offset, data))
            connection.execute("UPDATE budget SET used_bytes=used_bytes+? WHERE id=?", (len(data), policy.budget_id))
            connection.execute("UPDATE acquisition SET stored_bytes=? WHERE id=?", (offset + len(data), policy.grant_id))
        return receipt

    @staticmethod
    def _verify_integrity(connection, policy: LLMArtifactAcquisitionPolicyV1) -> None:
        digest = sha256()
        size = 0
        for offset, chunk in connection.execute(
            "SELECT start_offset, data FROM chunk WHERE grant_id=? ORDER BY start_offset", (policy.grant_id,),
        ):
            _require(offset == size and type(chunk) is bytes and 0 < len(chunk) <= _CHUNK_BYTES,
                     ReasonCode.QUARANTINED, "quarantine readback has noncontiguous or invalid bytes")
            digest.update(chunk)
            size += len(chunk)
        _require((size, digest.hexdigest()) == (policy.total_bytes, policy.artifact_sha256),
                 ReasonCode.QUARANTINED, "quarantine digest or size failed fresh readback")

    @staticmethod
    def _seal_receipt(policy: LLMArtifactAcquisitionPolicyV1, proof: str) -> LLMArtifactQuarantineReceiptV1:
        integrity = LLMArtifactIntegrityReceiptV1(
            policy.candidate_id, policy.revision, policy.artifact_sha256, policy.total_bytes,
        )
        return LLMArtifactQuarantineReceiptV1(policy.store_id, policy.grant_id, integrity,
                                               sha256(proof.encode("utf-8")).hexdigest())

    def seal_v1(self, gate: LLMArtifactGateAV1) -> LLMArtifactQuarantineReceiptV1:
        original_gate = gate
        with self._transaction(lambda: self._authorize_gate(original_gate)) as connection:
            policy, scope_hash = self._authorize_gate(gate)
            row = self._acquisition(connection, policy, scope_hash)
            _require(row is not None and row[1] == policy.total_bytes and row[3] is None,
                     ReasonCode.MODEL_ARTIFACT_REQUIRED, "quarantine byte coverage is incomplete or rolled back")
            proof = row[2]
            if proof is not None:
                original_gate = self._retained_gate(proof, policy.grant_id, scope_hash)
            self._verify_integrity(connection, policy)
            if proof is None:
                self._authorize_gate(gate)
                proof = deterministic_json(gate)
                connection.execute("UPDATE acquisition SET sealed_gate=? WHERE id=?", (proof, policy.grant_id))
            receipt = self._seal_receipt(policy, proof)
        return receipt

    def read_current_quarantine_v1(self, *, candidate_id: str, revision: str, sha256: str, total_bytes: int,
                                   host_id: str, store_id: str,
                                   quarantine_ref: str) -> LLMArtifactQuarantineReceiptV1 | None:
        """Resolve one canonical receipt from retained, verified bytes for an owner preview."""
        binding = self._binding
        if not (
            all(_identity(value) for value in (candidate_id, revision, host_id, quarantine_ref))
            and _digest(sha256) and _digest(store_id) and _byte_limit(total_bytes)
            and (host_id, store_id) == (binding.host_id, binding.store_id)
        ):
            return None
        try:
            with self._transaction() as connection:
                row = connection.execute(
                    """SELECT id, scope_hash, sealed_gate FROM acquisition
                       WHERE candidate_id=? AND revision=? AND artifact_sha256=?
                       AND stored_bytes=? AND sealed_gate IS NOT NULL AND rollback_id IS NULL""",
                    (candidate_id, revision, sha256, total_bytes),
                ).fetchone()
                if row is None:
                    return None
                grant_id, scope_hash, proof = row
                gate = self._retained_gate(proof, grant_id, scope_hash)
                policy = gate.policy
                if (policy.candidate_id, policy.revision, policy.artifact_sha256, policy.total_bytes) != (
                    candidate_id, revision, sha256, total_bytes,
                ):
                    return None
                receipt = self._seal_receipt(policy, proof)
                if receipt.quarantine_ref != quarantine_ref:
                    return None
                self._verify_integrity(connection, policy)
                self._authorize_gate(gate)
                return receipt
        except ComputationControlPlaneError:
            return None

    def rollback_v1(self, authorization: LLMArtifactRollbackV1) -> LLMArtifactRollbackReceiptV1:
        _require(type(authorization) is LLMArtifactRollbackV1 and _identity(authorization.rollback_id),
                 ReasonCode.EVIDENCE_GRANT_INVALID, "signed exact quarantine rollback is required")
        policy = authorization.policy
        scope = self._policy(policy)
        payload = {"operation": "ROLLBACK_QUARANTINE", "rollback_id": authorization.rollback_id, "acquisition": scope}

        def verify() -> None:
            self._control.verify_artifact_owner_evidence_v1(
                payload, authorization.evidence, purpose=LLMModelEvidencePurposeV1.ARTIFACT_ROLLBACK,
                scope=self._binding.host_id, evaluated_at=datetime.now(UTC),
            )

        with self._transaction(verify) as connection:
            verify()
            row = self._acquisition(connection, policy, _hash_json(scope))
            _require(row is not None and row[3] in (None, authorization.rollback_id),
                     ReasonCode.REVERSAL_INVALID, "rollback target is absent or already bound to another rollback")
            previous = connection.execute("SELECT id FROM acquisition WHERE rollback_id=?",
                                          (authorization.rollback_id,)).fetchone()
            _require(previous in (None, (policy.grant_id,)), ReasonCode.IDEMPOTENCY_CONFLICT,
                     "rollback id was used for another acquisition")
            if row[3] is None:
                connection.execute("DELETE FROM chunk WHERE grant_id=?", (policy.grant_id,))
                connection.execute("UPDATE acquisition SET rollback_id=? WHERE id=?",
                                   (authorization.rollback_id, policy.grant_id))
        return LLMArtifactRollbackReceiptV1(self._binding.store_id, policy.grant_id, authorization.rollback_id, row[1])
