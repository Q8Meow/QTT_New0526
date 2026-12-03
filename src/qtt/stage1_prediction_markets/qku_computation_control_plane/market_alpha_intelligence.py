"""Bounded Stage-1 research intake and proposal coordination."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from hashlib import sha256
import json
import re
from types import MappingProxyType

from ...memory.pr168_mem1.query_api import (
    ResearchConditionVersionV1,
    ResearchRetestDispositionV1,
    _research_retest_disposition_v1,
)
from ...plugins.source_intake import (
    ProvisionalResearchSubmissionV1,
    ResearchSubmissionV1,
    _normalize_research_submission_v1,
)
from ..orderbook_event_state_snapshot.handoff import _require_public_publication_handle_v1
from ..pr168_rp5e_stack_generator.stack_generator import (
    ResearchRecipeCandidateV1,
    ResearchRecipeV1,
    _select_research_recipe_v1,
)
from .agent_policy import (
    AgentCapabilityDecisionV1,
    AgentPolicyContextV2,
    AgentPolicyEvaluationBundleV2,
    AgentPolicyEvidenceViewV2,
)
from .context import _native_ident, _native_utc_nanoseconds, exact_decimal, parse_utc
from .errors import ComputationControlPlaneError, ContractValidationError, PersistenceContractError, ReasonCode, SourcePolicyError
from .llm_gateway import PromptAndToolTaintPolicyV1
from .parameter_policy import MarketAlphaStageProfileV1
from .point_in_time import PITDataContractErrorV1, PITReasonCodeV1
from .receipts import PUBLIC_LP08_OFFLINE_RESEARCH_CONSUMER_V1
from .serialization import deterministic_json
from .source_policy import _LP08OfflineSourceUseV1


class ResearchScanRouteV1(StrEnum):
    VENUE_NATIVE = "venue_native"
    OFFICIAL_EVENT = "official_event"
    APPROVED_DEEP_PUBLIC = "approved_deep_public"
    OWNER_DIRECTED = "owner_directed"


@dataclass(frozen=True, slots=True)
class ResearchCandidateKeyV1:
    stage_id: str
    venue_id: str | None
    event_ref: str
    contract_ref: str | None
    estimand_ref: str
    hypothesis_ref: str
    hypothesis_version: str
    formula_identity_or_none: str | None = None
    formula_version_or_none: str | None = None

    def __post_init__(self) -> None:
        for value in (self.stage_id, self.event_ref, self.estimand_ref, self.hypothesis_ref, self.hypothesis_version):
            _native_ident(value)
        for value in (self.venue_id, self.contract_ref, self.formula_identity_or_none, self.formula_version_or_none):
            if value is not None:
                _native_ident(value)
        if (self.formula_identity_or_none is None) != (self.formula_version_or_none is None):
            raise ContractValidationError(ReasonCode.INCOMPLETE_CONTRACT, "formula identity requires an exact version")
        if self.contract_ref is not None and self.venue_id is None:
            raise ContractValidationError(ReasonCode.INPUT_SCOPE_MISMATCH, "contract requires its venue")

    @property
    def candidate_ref(self) -> str:
        from .persistence import _lp08_ref_v1

        return _lp08_ref_v1(
            "CANDIDATE", self.stage_id, self.venue_id, self.event_ref, self.contract_ref, self.estimand_ref,
            self.hypothesis_ref, self.hypothesis_version, self.formula_identity_or_none, self.formula_version_or_none,
        )


@dataclass(frozen=True, slots=True)
class ResearchScanRequestV1:
    route: ResearchScanRouteV1
    candidate: ResearchCandidateKeyV1
    source_refs: tuple[str, ...]
    decision_at: datetime
    opportunity_expires_at: datetime
    condition: ResearchConditionVersionV1

    def __post_init__(self) -> None:
        if (
            type(self.route) is not ResearchScanRouteV1
            or type(self.candidate) is not ResearchCandidateKeyV1
            or type(self.condition) is not ResearchConditionVersionV1
            or type(self.source_refs) is not tuple
            or not self.source_refs
            or len(set(self.source_refs)) != len(self.source_refs)
        ):
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "invalid research submission")
        for value in self.source_refs:
            _native_ident(value)
        for field in ("decision_at", "opportunity_expires_at"):
            value = getattr(self, field)
            if type(value) is not datetime:
                raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "research clock must be typed")
            object.__setattr__(self, field, parse_utc(value, field_name=field))
        if self.decision_at >= self.opportunity_expires_at:
            raise ContractValidationError(ReasonCode.DEADLINE_EXCEEDED, "research has no remaining opportunity")


@dataclass(frozen=True, slots=True)
class AdmittedOwnerResearchRequestV1:
    request_ref: str
    author_id: str
    admission_ref: str
    submission: ResearchSubmissionV1
    candidate: ResearchCandidateKeyV1
    available_at: datetime
    expires_at: datetime
    reader_principal: str


@dataclass(frozen=True, slots=True)
class OfficialCpiReleaseProjectionV1:
    release_ref: str
    archive_title: str
    publisher_release_at: datetime
    one_month_percent: Decimal | None
    unadjusted_twelve_month_percent: Decimal
    qtt_available_at: datetime


@dataclass(frozen=True, slots=True)
class ResearchSourceObservationV1:
    source_ref: str
    version: str
    origin_ref: str
    observation_ns: int
    official_release: OfficialCpiReleaseProjectionV1 | None = None
    candidate_topic: str | None = None
    owner_submission: ProvisionalResearchSubmissionV1 | None = None


@dataclass(frozen=True, slots=True)
class _RetainedResearchPolicyV1:
    root_refs: tuple[str, ...]
    canonical_policy_json: str
    original_evidence_json: str
    digest: str

    def __post_init__(self) -> None:
        if (
            len(self.root_refs) != 5 or len(set(self.root_refs)) != 5
            or sha256(deterministic_json((
                self.root_refs, self.canonical_policy_json, self.original_evidence_json,
            )).encode("utf-8")).hexdigest() != self.digest
        ):
            raise ContractValidationError(ReasonCode.EVIDENCE_PROJECTION_MISMATCH, "retained scanner policy changed")


@dataclass(frozen=True, slots=True)
class ResearchScanResultV1:
    candidate_ref: str
    route: ResearchScanRouteV1
    decision_at: datetime
    source_refs: tuple[str, ...]
    admitted_origin_refs: tuple[str, ...]
    origins: tuple[ResearchSourceObservationV1, ...]
    reason_codes: tuple[str, ...]
    diagnostic: str | None
    recipe: ResearchRecipeV1 | None
    policy: AgentPolicyEvaluationBundleV2 | _RetainedResearchPolicyV1 | None
    prior_disposition: ResearchRetestDispositionV1 | None
    economic_decision_ref: str | None
    confidence: str = "CANDIDATE_PROVISIONAL"
    terminal_readback_ref: str | None = None
    lifecycle: ResearchLifecycleProjectionV1 | None = None
    source_bindings: tuple[tuple[str, ...], ...] = ()
    policy_evidence_json: str = ""


def _parse_bls_cpi_release_v1(grant, original) -> OfficialCpiReleaseProjectionV1:
    # Only the attributed release header and preserved Table A row are admissible.
    if grant.source_url != f"https://www.bls.gov/news.release/archives/cpi_{grant.publisher_release_at:%m%d%Y}.htm":
        raise SourcePolicyError(ReasonCode.EVIDENCE_ORIGIN_MISMATCH, "unsupported official archive locator")
    try:
        header, title, cells, empty = original.original_publication.decode("utf-8", "strict").split("\n")
    except ValueError as exc:
        raise SourcePolicyError(ReasonCode.INPUT_SCHEMA_MISMATCH, "invalid CPI archive projection") from exc
    row = cells.split("\t")
    heading = re.fullmatch(r"CONSUMER PRICE INDEX - [A-Z]+ [0-9]{4}", title)
    stamp = re.fullmatch(
        r"8:30 a\.m\. \(ET\) [A-Za-z]+, [A-Za-z]+ [0-9]{1,2}, [0-9]{4} {5}(USDL-[0-9]{2}-[0-9]{4})",
        header,
    )
    if (
        empty or heading is None or stamp is None
        or stamp.group(1) != grant.source_ref
        or len(row) != 9 or row[0] != "All items"
        or any(re.fullmatch(r"-|[+-]?[0-9]+\.[0-9]", value) is None for value in row[1:-1])
        or re.fullmatch(r"[+-]?[0-9]+\.[0-9]", row[-1]) is None
    ):
        raise SourcePolicyError(ReasonCode.INPUT_SCHEMA_MISMATCH, "CPI release header or Table A row changed")
    one_month = None if row[-2] == "-" else exact_decimal(row[-2], field_name="CPI one-month percent")
    return OfficialCpiReleaseProjectionV1(
        release_ref=stamp.group(1),
        archive_title=title,
        publisher_release_at=grant.publisher_release_at,
        one_month_percent=one_month,
        unadjusted_twelve_month_percent=exact_decimal(row[-1], field_name="CPI unadjusted annual percent"),
        qtt_available_at=original.qtt_available_at,
    )


def _parse_deep_public_topic_v1(payload: bytes, *, hypothesis_ref: str) -> str:
    try:
        root = json.loads(payload)
    except (ValueError, UnicodeError) as exc:
        raise SourcePolicyError(ReasonCode.INPUT_SCHEMA_MISMATCH, "invalid structured public research input") from exc
    if (
        type(root) is not dict or set(root) != {"hypothesis_ref", "topic"}
        or root["hypothesis_ref"] != hypothesis_ref
        or type(root["topic"]) is not str or not root["topic"].strip()
        or deterministic_json(root).encode("utf-8") != payload
        or not PromptAndToolTaintPolicyV1.permits_text(root["topic"])
    ):
        raise SourcePolicyError(ReasonCode.DATA_SCOPE_MISMATCH, "unadmitted or tainted public research material")
    return root["topic"]


def _research_origin_from_row_v1(row):
    row = row.copy()
    if row["official_release"] is not None:
        projection = row["official_release"].copy()
        for key in ("publisher_release_at", "qtt_available_at"):
            projection[key] = parse_utc(projection[key], field_name=key)
        for key in ("one_month_percent", "unadjusted_twelve_month_percent"):
            if projection[key] is not None:
                projection[key] = exact_decimal(projection[key], field_name=key)
        row["official_release"] = OfficialCpiReleaseProjectionV1(**projection)
    if row["owner_submission"] is not None:
        from ...plugins.source_intake import ResearchSubmissionKindV1

        submission = row["owner_submission"].copy()
        submission["kind"] = ResearchSubmissionKindV1(submission["kind"])
        row["owner_submission"] = ProvisionalResearchSubmissionV1(**submission)
    return ResearchSourceObservationV1(**row)


def _research_recipe_from_row_v1(row):
    return ResearchRecipeV1(
        profile_ref=row["profile_ref"], profile_generation=row["profile_generation"],
        input_lock_ref=row["input_lock_ref"], considered=row["considered"],
        selected=tuple(tuple(key) for key in row["selected"]),
        pruned=tuple(tuple(key) for key in row["pruned"]),
        slot_cap=row["slot_cap"],
        retained_origins=tuple((tuple(key), tuple(refs)) for key, refs in row["retained_origins"]),
        rejected=tuple((tuple(key), origin_ref, reason) for key, origin_ref, reason in row["rejected"]),
    )


class MarketAlphaIntelligenceControlPlaneV1:
    """One event-driven research workflow, called after the existing capability admission."""

    def __init__(
        self, *, profile, owner_store, owner_context, offline_source_uses,
        maximum_description_bytes,
    ) -> None:
        from .persistence import LP08ResearchStoreV1

        if (
            type(owner_store) is not LP08ResearchStoreV1
            or owner_context is not owner_store._contexts.owner
            or type(profile) is not MarketAlphaStageProfileV1
            or profile.profile_ref != owner_store._profile_ref
            or type(offline_source_uses) is not dict
            or any(
                type(use) is not _LP08OfflineSourceUseV1 or use._owner is not owner_store
                or use._grant.source_ref != ref for ref, use in offline_source_uses.items()
            )
            or type(maximum_description_bytes) is not int
            or not 1 <= maximum_description_bytes <= owner_store._limits["canonical_request_utf8_bytes"]
        ):
            raise ContractValidationError(ReasonCode.OWNER_DATA_MISSING, "scanner owners are not bound")
        self._profile = profile
        self._owner_store = owner_store
        self._current_owner_state = owner_store._lp08_scanner_state_v1
        self._monotonic_ns = owner_store._monotonic_ns
        self._offline_source_uses = MappingProxyType(offline_source_uses.copy())
        self._maximum_description_bytes = maximum_description_bytes

    def observe_empty_cycle_v1(self) -> ResearchLifecycleProjectionV1:
        now, generation = self._current_owner_state()
        self._profile.require_current(observed_at_utc=now, generation=generation, scope_ref=self._profile.scope_ref)
        return _project_scan_lifecycle_v1(
            None, now=now, profile=self._profile, policy=None, reason_codes=(), origins=(),
            recipe=None, prior_disposition=None, previous_memory=None,
        )

    def _prepare_recipe_v1(self, candidates, *, context, input_lock_ref, owner_registry, policy_priorities):
        return _select_research_recipe_v1(
            candidates, profile=self._profile, context=context, input_lock_ref=input_lock_ref,
            owner_registry=owner_registry, policy_priorities=policy_priorities,
        )

    def _require_profile_v1(self, request, scope_ref, started_at):
        now, generation = self._current_owner_state()
        self._profile.require_current(observed_at_utc=now, generation=generation, scope_ref=scope_ref)
        elapsed = self._monotonic_ns() - started_at
        if elapsed < 0 or elapsed >= self._profile.max_local_duration_ns or now >= request.opportunity_expires_at:
            raise ContractValidationError(ReasonCode.DEADLINE_EXCEEDED, "bounded research deadline expired")
        return now

    def _venue_source_scope_v1(self, request, source_ref, *, allow_missing=False):
        publication = self._owner_store._resolve_lp08_scanner_venue_v1(source_ref)
        if publication is None and allow_missing:
            return None
        entry = _require_public_publication_handle_v1(publication=publication)
        scope = entry[1]._scope
        if (
            entry[12] is not False
            or PUBLIC_LP08_OFFLINE_RESEARCH_CONSUMER_V1 not in scope.permitted_consumer_ids
            or scope.profile_id.value != request.candidate.venue_id
            or request.candidate.contract_ref not in scope.instrument_ids
            or not any(meta.instrument_id == request.candidate.contract_ref
                       and meta.event_id_or_none == request.candidate.event_ref for meta in entry[4])
            or source_ref != entry[7].record_id
        ):
            raise SourcePolicyError(ReasonCode.EVIDENCE_SOURCE_PURPOSE_DENIED, "venue publication not admitted for LP08")
        return entry

    def _read_venue_v1(self, request, source_ref):
        entry = self._venue_source_scope_v1(request, source_ref)
        if not any(state.instrument_id == request.candidate.contract_ref for state in entry[3].values()):
            raise SourcePolicyError(ReasonCode.EVIDENCE_INPUT_UNAVAILABLE, "venue state is unavailable for LP08")
        if entry[8] > _native_utc_nanoseconds(request.decision_at.isoformat()):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CAPABILITY_UNAVAILABLE, "strategy availability occurs after the decision cutoff",
            )
        return ResearchSourceObservationV1(source_ref, entry[11], entry[7].record_id, entry[8])

    def _read_owner_v1(self, request, source_ref, admission, now):
        owner = self._owner_store._read_lp08_owner_intake_v1(
            source_ref, expected_candidate=request.candidate, reader_principal=admission.principal_id,
        )
        if (
            type(owner) is not AdmittedOwnerResearchRequestV1
            or owner.request_ref != source_ref
            or owner.reader_principal != admission.principal_id
            or owner.candidate != request.candidate
            or not owner.available_at <= request.decision_at <= now < owner.expires_at
        ):
            raise SourcePolicyError(ReasonCode.EVIDENCE_GRANT_INVALID, "owner proposal lacks matching request admission")
        proposal = _normalize_research_submission_v1(
            owner.submission, actor_id=owner.author_id, actor_admission_ref=owner.admission_ref,
            maximum_description_bytes=self._maximum_description_bytes,
        )
        return ResearchSourceObservationV1(
            source_ref, proposal.component_version, proposal.original_evidence_ref,
            _native_utc_nanoseconds(owner.available_at.isoformat()), owner_submission=proposal,
        )

    def _read_source_v1(self, request, source_ref, admission, now):
        match request.route:
            case ResearchScanRouteV1.VENUE_NATIVE:
                return self._read_venue_v1(request, source_ref)
            case ResearchScanRouteV1.OWNER_DIRECTED:
                return self._read_owner_v1(request, source_ref, admission, now)
        use = self._offline_source_uses.get(source_ref)
        if type(use) is not _LP08OfflineSourceUseV1:
            raise SourcePolicyError(ReasonCode.SOURCE_RIGHTS_BLOCKED, "archive source has no current owner grant")
        grant, original = use.read(
            source_ref=source_ref, route=request.route.value, stage_policy_ref=self._profile.profile_ref,
            cutoff=request.decision_at,
        )
        clock_ns = _native_utc_nanoseconds(original.qtt_available_at.isoformat())
        if request.route is ResearchScanRouteV1.OFFICIAL_EVENT:
            if grant.source_ref != request.candidate.event_ref:
                raise SourcePolicyError(ReasonCode.INPUT_SCOPE_MISMATCH, "official event differs from candidate")
            cpi = _parse_bls_cpi_release_v1(grant, original)
            return ResearchSourceObservationV1(source_ref, grant.source_version, grant.grant_ref, clock_ns, cpi)
        topic = _parse_deep_public_topic_v1(
            original.original_publication, hypothesis_ref=request.candidate.hypothesis_ref,
        )
        return ResearchSourceObservationV1(source_ref, grant.source_version, grant.grant_ref, clock_ns, candidate_topic=topic)

    def _current_source_binding_v1(self, request, source_ref, admission, *, allow_missing=False):
        if request.route is ResearchScanRouteV1.VENUE_NATIVE:
            entry = self._venue_source_scope_v1(request, source_ref, allow_missing=allow_missing)
            if entry is None:
                return None
            return source_ref, entry[11], entry[7].record_id, str(entry[8])
        if request.route is ResearchScanRouteV1.OWNER_DIRECTED:
            intake = self._owner_store._resolve_lp08_owner_intake_v1(
                source_ref, expected_candidate=request.candidate, reader_principal=admission.principal_id,
            )
            if intake is None:
                if allow_missing:
                    return None
                raise SourcePolicyError(ReasonCode.EVIDENCE_GRANT_INVALID, "owner intake has no current grant")
            record, body = intake
            return (
                source_ref, body["source_version"], body["original_evidence_ref"], str(record.observed_utc_ns),
                record.record_id,
            )
        use = self._offline_source_uses.get(source_ref)
        if type(use) is not _LP08OfflineSourceUseV1:
            if allow_missing and use is None:
                return None
            raise SourcePolicyError(ReasonCode.SOURCE_RIGHTS_BLOCKED, "archive source has no current owner grant")
        use.require_current(
            source_ref=source_ref, route=request.route.value, stage_policy_ref=self._profile.profile_ref,
        )
        grant = use._grant
        if request.route is ResearchScanRouteV1.OFFICIAL_EVENT and grant.source_ref != request.candidate.event_ref:
            raise SourcePolicyError(ReasonCode.INPUT_SCOPE_MISMATCH, "official event differs from candidate")
        return (
            source_ref, grant.source_version, grant.grant_ref, grant.publication_sha256,
            grant.reuse_terms_sha256, use._original_ref, use._availability_ref,
        )

    def _restore_terminal_v1(self, request, admission, context, retained, started_at):
        terminal, body = retained
        source_bindings = tuple(tuple(row) for row in body["source_bindings"])
        witnessed = {row[0]: row for row in source_bindings}
        if tuple(witnessed) != tuple(ref for ref in sorted(request.source_refs) if ref in witnessed) or (
            len(witnessed) != len(source_bindings)
        ):
            raise SourcePolicyError(ReasonCode.EVIDENCE_ORIGIN_MISMATCH, "cached scanner source identity changed")
        for ref in sorted(request.source_refs):
            self._require_profile_v1(request, context.market_scope_ref, started_at)
            bound = witnessed.get(ref)
            current = self._current_source_binding_v1(request, ref, admission, allow_missing=bound is None)
            if bound is None:
                continue
            if current != bound:
                raise SourcePolicyError(ReasonCode.EVIDENCE_ORIGIN_MISMATCH, "cached scanner source identity changed")
            if request.route in (ResearchScanRouteV1.OFFICIAL_EVENT, ResearchScanRouteV1.APPROVED_DEEP_PUBLIC):
                use = self._offline_source_uses[ref]
                original = self._owner_store._read_lp08_offline_archive_v1(
                    grant=use._grant, signature=use._signature,
                    original_ref=use._original_ref, availability_ref=use._availability_ref,
                )
                if (
                    sha256(original.original_publication).hexdigest() != use._grant.publication_sha256
                    or sha256(original.original_reuse_terms).hexdigest() != use._grant.reuse_terms_sha256
                ):
                    raise SourcePolicyError(ReasonCode.EVIDENCE_ORIGIN_MISMATCH, "cached scanner original bytes changed")
                if self._current_source_binding_v1(request, ref, admission) != bound:
                    raise SourcePolicyError(ReasonCode.EVIDENCE_ORIGIN_MISMATCH, "cached scanner consent changed")
        reasons = tuple(body["reason_codes"])
        import base64
        import zlib

        ceiling = self._owner_store._limits["upto_read_bytes_per_receiver_operation"]
        decoder = zlib.decompressobj()
        try:
            payload = decoder.decompress(base64.b64decode(body["policy_zlib_b64"], validate=True), ceiling + 1)
            if (not decoder.eof or decoder.unused_data or decoder.unconsumed_tail
                    or len(payload) != body["policy_bytes"] or len(payload) > ceiling):
                raise ValueError("scanner retained policy length")
            canonical_policy = payload.decode("utf-8")
        except (ValueError, zlib.error) as error:
            raise ContractValidationError(
                ReasonCode.EVIDENCE_PROJECTION_MISMATCH, "retained scanner policy is not a bounded original",
            ) from error
        policy = _RetainedResearchPolicyV1(
            tuple(body["root_refs"]), canonical_policy, body["policy_evidence_json"], body["policy_digest"],
        )
        raw_recipe = body["retained_recipe"]
        prior = body["prior_disposition"]
        result = ResearchScanResultV1(
            candidate_ref=request.candidate.candidate_ref, route=request.route, decision_at=request.decision_at,
            source_refs=tuple(sorted(request.source_refs)), admitted_origin_refs=tuple(body["origin_refs"]),
            origins=tuple(map(_research_origin_from_row_v1, body["origins"])), reason_codes=reasons,
            diagnostic=body["diagnostic"], recipe=_research_recipe_from_row_v1(raw_recipe) if raw_recipe is not None else None,
            policy=policy, prior_disposition=ResearchRetestDispositionV1(prior) if prior is not None else None,
            economic_decision_ref=body["economic_decision_ref"], terminal_readback_ref=terminal.record_id,
            lifecycle=ResearchLifecycleProjectionV1.from_portable_v1(body["lifecycle"]),
            source_bindings=source_bindings, policy_evidence_json=policy.original_evidence_json,
        )
        for ref in sorted(request.source_refs):
            self._require_profile_v1(request, context.market_scope_ref, started_at)
            bound = witnessed.get(ref)
            current = self._current_source_binding_v1(request, ref, admission, allow_missing=bound is None)
            if bound is not None and current != bound:
                raise SourcePolicyError(ReasonCode.EVIDENCE_ORIGIN_MISMATCH, "cached scanner source changed before return")
        return result

    def _evaluate_admitted_v1(self, request, *, admission, context, evidence, **recipe_scope):
        with self._owner_store._lock:
            return self._evaluate_with_custody_v1(
                request, admission=admission, context=context, evidence=evidence, **recipe_scope,
            )

    def _evaluate_with_custody_v1(
        self, request: ResearchScanRequestV1, *, admission: AgentCapabilityDecisionV1,
        context: AgentPolicyContextV2, evidence: AgentPolicyEvidenceViewV2,
        recipe_inputs: tuple[ResearchRecipeCandidateV1, ...] = (), computation_context=None,
        owner_registry=None, policy_priorities=(), authorized_retest_limit: int = 0,
        lifecycle_owner_state: ResearchLifecycleOwnerStateV1 | None = None,
        lifecycle_ref: str | None = None,
    ) -> ResearchScanResultV1:
        from .agent_policy import (
            _compose_agent_policy_evaluation_v1, _evaluate_launch_agent_evi_v2,
            _preflight_launch_agent_policy_v1, build_lp08_agent_budget_consumption_v1,
        )

        if type(admission) is not AgentCapabilityDecisionV1 or not admission.eligible:
            raise ContractValidationError(ReasonCode.CAPABILITY_DENIED, "scanner requires one admitted operation")
        if (
            type(request) is not ResearchScanRequestV1
            or type(context) is not AgentPolicyContextV2
            or type(evidence) is not AgentPolicyEvidenceViewV2
            or request.route.value not in self._profile.source_routes
            or request.candidate.stage_id != self._profile.stage_id
            or (request.candidate.venue_id is not None and request.candidate.venue_id not in self._profile.venue_ids)
            or context.candidate_scope_ref != request.candidate.candidate_ref
            or context.parameter_policy_ref != self._profile.profile_ref
            or len(request.source_refs) > self._profile.max_recipe_inputs
        ):
            raise ContractValidationError(ReasonCode.INPUT_SCOPE_MISMATCH, "research request exceeds current Stage-1 scope")
        _preflight_launch_agent_policy_v1(admission, context, self._current_owner_state)
        started_at = self._monotonic_ns()
        cached = self._owner_store._load_lp08_scan_terminal_v1(request, admission, context)
        if cached is not None:
            self._owner_store._check_lp08_lifecycle_v1(lifecycle_ref, request.candidate.candidate_ref)
            return self._restore_terminal_v1(request, admission, context, cached, started_at)
        origin_rows = []
        source_bindings = []
        reasons = list(evidence.blocking_reason_codes)
        diagnostic = None
        recipe = None
        prior_disposition = None
        previous = None
        consumed_units = 0
        consumed_ns = 0
        recovered_ns = 0
        work_refs = []
        budget = evidence.budget
        evi = evidence.evi_input
        cost_units = self._owner_store._limits["component_cost_units"]
        expires_ns = _native_utc_nanoseconds(context.valid_until_utc.isoformat())

        def remaining_ns(now, *, apply_uncertainty=True):
            if budget is None or evi is None:
                return 0
            elapsed = self._monotonic_ns() - started_at
            wall_remaining = min(expires_ns, _native_utc_nanoseconds(request.opportunity_expires_at.isoformat()),
                                 _native_utc_nanoseconds(self._profile.expires_at_utc.isoformat()))
            wall_remaining -= _native_utc_nanoseconds(now.isoformat())
            available = min(budget.effective_remaining_time_ns, evi.remaining_ns, self._profile.max_local_duration_ns)
            parent_remaining = evidence.parent_remaining_ns
            if parent_remaining is not None:
                available = min(available, parent_remaining)
            uncertainty = evidence.deadline_uncertainty_ns if apply_uncertainty else 0
            return max(0, min(wall_remaining, available - elapsed - recovered_ns) - uncertainty)

        def increment_refusal(now):
            state = _current_research_lifecycle_owner_v1(request, now, self._profile, lifecycle_owner_state)
            if state is None:
                return "RESEARCH_DEPTH_OWNER_STATE_UNAVAILABLE"
            if state.retire_ref is not None or state.cooldown_until is not None and now < state.cooldown_until:
                return "RESEARCH_RETIRED_OR_IN_COOLDOWN"
            if (
                budget is None or evi is None or lifecycle_ref is None or evidence.parent_cancel_ref is not None
                or evi.policy_ref != context.parameter_policy_ref or budget.profile_ref != context.parameter_policy_ref
                or budget.task_instance_ref != context.input_lock_id
                or dict(budget.available_units).get("local_compute_units", 0) < consumed_units + cost_units
                or remaining_ns(now) <= 0
            ):
                return "RESEARCH_INCREMENTAL_BUDGET_UNAVAILABLE"
            value = _evaluate_launch_agent_evi_v2(evi)
            if value is None or not value.is_finite():
                return "RESEARCH_INCREMENTAL_VALUE_UNAVAILABLE"
            if value <= 0:
                return "RESEARCH_NONPOSITIVE_EVI"
            return None

        def require_bound_sources(bindings):
            self._require_profile_v1(request, context.market_scope_ref, started_at)
            self._owner_store._check_lp08_lifecycle_v1(lifecycle_ref, request.candidate.candidate_ref)
            for original in bindings:
                self._require_profile_v1(request, context.market_scope_ref, started_at)
                if self._current_source_binding_v1(request, original[0], admission) != original:
                    raise SourcePolicyError(ReasonCode.EVIDENCE_ORIGIN_MISMATCH, "scanner source changed before publication")

        def run_work(scope_ref, depth, bindings, perform):
            nonlocal consumed_units, consumed_ns, recovered_ns

            def current():
                require_bound_sources(bindings)

            current()
            claim_ref = self._owner_store._reserve_lp08_scan_depth_v1(
                request.candidate.candidate_ref, scope_ref, depth, holder_ref=context.input_lock_id,
                source_bindings=bindings, current=current, expires=expires_ns,
            )
            if claim_ref is None:
                return None
            settlement = self._owner_store._load_lp08_scan_work_v1(claim_ref, context.input_lock_id)
            if settlement is None:
                now = self._require_profile_v1(request, context.market_scope_ref, started_at)
                allowed_duration = remaining_ns(now)
                if allowed_duration <= 0:
                    raise ContractValidationError(ReasonCode.DEADLINE_EXCEEDED, "bounded research increment expired")
                began = self._monotonic_ns()
                try:
                    outcome = {"value": perform(), "failure": None}
                except PersistenceContractError:
                    raise
                except ComputationControlPlaneError as error:
                    outcome = {"value": None, "failure": (error.reason_code.value, str(error))}
                duration = self._monotonic_ns() - began
                if duration < 0:
                    raise ContractValidationError(ReasonCode.DEADLINE_EXCEEDED, "local research clock regressed")
                outcome["deadline_exhausted"] = duration >= allowed_duration
                settlement = self._owner_store._settle_lp08_scan_work_v1(
                    claim_ref, request.candidate.candidate_ref, context.input_lock_id, duration, outcome,
                    current=current, expires=expires_ns,
                )
            else:
                recovered_ns += settlement[0]
            duration, outcome = settlement
            consumed_units += cost_units
            consumed_ns += duration
            work_refs.append(claim_ref)
            if outcome["deadline_exhausted"]:
                raise ContractValidationError(ReasonCode.DEADLINE_EXCEEDED, "bounded research increment expired")
            if outcome["failure"] is not None:
                reason_code, detail = outcome["failure"]
                raise ContractValidationError(ReasonCode(reason_code), detail)
            return outcome["value"]

        def read_material(bindings):
            observed, witnessed = [], []
            failure = None
            for binding in bindings:
                try:
                    now = self._require_profile_v1(request, context.market_scope_ref, started_at)
                    source_ref = binding[0]
                    if binding != self._current_source_binding_v1(request, source_ref, admission):
                        raise SourcePolicyError(ReasonCode.EVIDENCE_ORIGIN_MISMATCH, "scanner source changed before material read")
                    witnessed.append(binding)
                    observed.append(json.loads(deterministic_json(self._read_source_v1(request, source_ref, admission, now))))
                except PersistenceContractError:
                    raise
                except ComputationControlPlaneError as error:
                    reason = error.pit_reason_code if isinstance(error, PITDataContractErrorV1) else error.reason_code
                    failure = (reason.value, str(error))
                    break
            return dict(origins=observed, witnessed=witnessed, failure=failure)

        try:
            now = self._require_profile_v1(request, context.market_scope_ref, started_at)
            if request.decision_at > now:
                raise ContractValidationError(ReasonCode.FUTURE_CONTEXT, "research decision is in the future")
            previous = self._owner_store._read_lp08_scan_memory_v1(
                request.candidate.candidate_ref, request.condition.condition_ref,
            )
            if previous is not None:
                refusal = increment_refusal(now)
                prior_disposition = _research_retest_disposition_v1(
                    previous, candidate_ref=request.candidate.candidate_ref, condition=request.condition,
                    current_time=now, opportunity_expires_at=request.opportunity_expires_at,
                    retest_limit=authorized_retest_limit, budget_available=not reasons and refusal is None,
                )
                if prior_disposition is ResearchRetestDispositionV1.SUPPRESSED:
                    if refusal is not None:
                        reasons.append(refusal)
                    raise ContractValidationError(ReasonCode.OPERATION_BLOCKED, previous.refusal_reason)
            if not reasons:
                retesting = prior_disposition is ResearchRetestDispositionV1.RETEST
                if retesting:
                    prior_disposition = ResearchRetestDispositionV1.SUPPRESSED
                bindings = tuple(self._current_source_binding_v1(request, ref, admission)
                                 for ref in sorted(request.source_refs))
                if retesting:
                    old_condition = previous.condition
                    if (
                        request.condition.source_version == old_condition.source_version
                        or request.condition.source_version not in {row[1] for row in bindings}
                        or any(getattr(request.condition, field) != getattr(old_condition, field)
                               for field in ("regime_version", "cost_version", "model_version"))
                    ):
                        raise ContractValidationError(
                            ReasonCode.OPERATION_BLOCKED, "condition change has no current material owner evidence",
                        )
                    material = run_work(request.condition.condition_ref, "MATERIAL_RETEST", bindings,
                                        lambda: read_material(bindings))
                    if material is None:
                        raise ContractValidationError(ReasonCode.OPERATION_BLOCKED, "research retest already reserved")
                    prior_disposition = ResearchRetestDispositionV1.RETEST
                else:
                    material = read_material(bindings)
                source_bindings.extend(map(tuple, material["witnessed"]))
                if material["failure"] is not None:
                    reason, diagnostic = material["failure"]
                    reasons.append(reason)
                else:
                    origin_rows.extend(_research_origin_from_row_v1(row) for row in material["origins"])
                now = self._require_profile_v1(request, context.market_scope_ref, started_at)
                if not reasons and any(
                    origin.official_release is not None and origin.official_release.one_month_percent is None
                    for origin in origin_rows
                ):
                    reasons.append(ReasonCode.EVIDENCE_INPUT_UNAVAILABLE.value)
                    diagnostic = "official CPI one-month value is missing"
                elif not reasons:
                    depth, stops = _precheck_scan_depth_v1(
                        request, now=now, profile=self._profile, evidence=evidence, owner_state=lifecycle_owner_state,
                    )
                    if (not stops and increment_refusal(now) is None
                            and depth is ResearchDepthV1.STANDARD_RESEARCH and computation_context is not None):
                        if not recipe_inputs:
                            from .implementation_registry import CURRENT_IMPLEMENTATION_REGISTRY

                            formula = request.candidate.formula_identity_or_none
                            original = CURRENT_IMPLEMENTATION_REGISTRY.get(formula)
                            if (
                                original is not None
                                and original.contract.implementation_id == request.candidate.formula_version_or_none
                                and any(pin.implementation_id == original.contract.implementation_id
                                        for pin in computation_context.implementation_versions)
                            ):
                                recipe_inputs = tuple(
                                    ResearchRecipeCandidateV1(
                                        formula, original.contract.specification_version, request.candidate.estimand_ref,
                                        context.input_lock_id, row.origin_ref,
                                    ) for row in origin_rows
                                )
                                if recipe_inputs:
                                    policy_priorities = ((recipe_inputs[0].component_key, 1),)
                        if recipe_inputs:
                            recipe_row = run_work(lifecycle_ref, depth, tuple(source_bindings), lambda: asdict(
                                self._prepare_recipe_v1(
                                    recipe_inputs, context=computation_context, input_lock_ref=context.input_lock_id,
                                    owner_registry=owner_registry, policy_priorities=policy_priorities,
                                )
                            ))
                            if recipe_row is not None:
                                recipe = _research_recipe_from_row_v1(recipe_row)
                                if not recipe.selected:
                                    reasons.append(ReasonCode.NO_APPLICABLE_STACK.value)
                            else:
                                reasons.append("RESEARCH_DEPTH_ALREADY_RESERVED")
        except PersistenceContractError:
            raise
        except ComputationControlPlaneError as error:
            reasons.append(
                error.pit_reason_code.value if isinstance(error, PITDataContractErrorV1) else error.reason_code.value
            )
            diagnostic = str(error)
            origin_rows.clear()
            recipe = None

        def publication_fence():
            require_bound_sources(source_bindings)

        try:
            publication_fence()
        except ComputationControlPlaneError as error:
            reasons.append(error.reason_code.value)
            diagnostic = str(error)
            origin_rows.clear()
            source_bindings.clear()
            recipe = None
        unique_reasons = tuple(dict.fromkeys(reasons))
        now, _generation = self._current_owner_state()
        budget_receipt = None if budget is None else build_lp08_agent_budget_consumption_v1(
            context=context, receipt_ref=budget.receipt_id, reserved_units=0, consumed_units=consumed_units,
            duration_consumed_ns=consumed_ns, remaining_ns=remaining_ns(now, apply_uncertainty=False),
            observed_at_utc=budget.recorded_at_utc,
        )
        if budget_receipt is not None and work_refs:
            budget_receipt = replace(budget_receipt, child_reservation_refs=tuple(sorted(work_refs)))
        projected_evidence = replace(evidence, blocking_reason_codes=unique_reasons, budget=budget_receipt)
        policy = _compose_agent_policy_evaluation_v1(
            admission, context=context, evidence=projected_evidence,
            current_owner_state=self._current_owner_state,
        )
        now, _generation = self._current_owner_state()
        lifecycle = _project_scan_lifecycle_v1(
            request, now=now, profile=self._profile, policy=policy, reason_codes=unique_reasons,
            origins=tuple(origin_rows), recipe=recipe, prior_disposition=prior_disposition,
            previous_memory=previous, attention_owner_state=lifecycle_owner_state,
        )
        economic = policy.fusion.economic_decision_receipt_ref_or_explicit_absence
        result = ResearchScanResultV1(
            candidate_ref=request.candidate.candidate_ref, route=request.route, decision_at=request.decision_at,
            source_refs=tuple(sorted(request.source_refs)),
            admitted_origin_refs=tuple(sorted({origin.origin_ref for origin in origin_rows})),
            origins=tuple(origin_rows), reason_codes=unique_reasons, diagnostic=diagnostic,
            recipe=recipe, policy=policy, prior_disposition=prior_disposition,
            economic_decision_ref=economic if economic != "ABSENT_NOT_AUTHORIZED" else None,
            lifecycle=lifecycle, source_bindings=tuple(source_bindings),
            policy_evidence_json=deterministic_json(projected_evidence),
        )
        return self._owner_store._commit_lp08_scan_terminal_v1(request, result, admission, context, publication_fence)


class ResearchDepthV1(StrEnum):
    FAST_SCREEN = "FAST_SCREEN"
    STANDARD_RESEARCH = "STANDARD_RESEARCH"
    DEEP_CHALLENGE = "DEEP_CHALLENGE"
    OWNER_PROPOSAL = "OWNER_PROPOSAL"


class ResearchAttentionDispositionV1(StrEnum):
    UNSUBSCRIBED = "UNSUBSCRIBED"
    NO_MATERIAL_UPDATE = "NO_MATERIAL_UPDATE"
    QUEUED_DIGEST = "QUEUED_DIGEST"
    QUIET_DEFERRED = "QUIET_DEFERRED"
    OWNER_REVIEW = "OWNER_REVIEW"
    CRITICAL_BYPASS = "CRITICAL_BYPASS"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    EXPIRED = "EXPIRED"
    OWNER_CHANNEL_UNAVAILABLE = "OWNER_CHANNEL_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class ResearchSourceMetricV1:
    name: str
    value: str | None
    unit: str | None
    evidence_ref: str | None
    availability: str

    def __post_init__(self) -> None:
        if self.availability not in ("SOURCE_BOUND", "UNAVAILABLE_EXACT_OWNER_EVIDENCE"):
            raise ContractValidationError(ReasonCode.INPUT_SCHEMA_MISMATCH, "unknown research metric state")
        _native_ident(self.name)
        if self.availability == "SOURCE_BOUND":
            _native_ident(self.evidence_ref)
            _native_ident(self.unit)
            exact_decimal(self.value, field_name=self.name)
        elif any(value is not None for value in (self.value, self.unit, self.evidence_ref)):
            raise ContractValidationError(ReasonCode.INPUT_SCHEMA_MISMATCH, "unavailable research metric has a value")


@dataclass(frozen=True, slots=True)
class ResearchOwnerAttentionStateV1:
    """A current local projection from the subscribed owner and delivery policy."""

    policy_ref: str
    owner_binding_ref: str
    expires_at: datetime
    quiet_until: datetime | None = None
    next_digest_at: datetime | None = None
    acknowledgement_ref: str | None = None
    primary_channel: str | None = None
    fallback_channel: str | None = None
    primary_available: bool = False
    fallback_available: bool = False
    immediate_review_admitted: bool = False
    critical_control_ref: str | None = None

    def __post_init__(self) -> None:
        for value in (self.policy_ref, self.owner_binding_ref):
            _native_ident(value)
        for value in (self.acknowledgement_ref, self.primary_channel, self.fallback_channel, self.critical_control_ref):
            if value is not None:
                _native_ident(value)
        for name in ("expires_at", "quiet_until", "next_digest_at"):
            if (value := getattr(self, name)) is not None:
                object.__setattr__(self, name, parse_utc(value, field_name=name))
        if not all(type(value) is bool for value in (
            self.primary_available, self.fallback_available, self.immediate_review_admitted,
        )):
            raise ContractValidationError(ReasonCode.INPUT_SCHEMA_MISMATCH, "untyped owner attention state")


@dataclass(frozen=True, slots=True)
class ResearchLifecycleOwnerStateV1:
    """Joined proposal evidence already authorized for the candidate and policy."""

    profile_ref: str
    profile_generation: int
    candidate_ref: str
    admitted_receipt_refs: tuple[str, ...]
    depth: ResearchDepthV1
    observed_at: datetime
    expires_at: datetime
    metrics: tuple[ResearchSourceMetricV1, ...] = ()
    independent_challenge_ref: str | None = None
    owner_review_ref: str | None = None
    retire_ref: str | None = None
    cooldown_until: datetime | None = None
    attention: ResearchOwnerAttentionStateV1 | None = None

    def __post_init__(self) -> None:
        _native_ident(self.profile_ref)
        _native_ident(self.candidate_ref)
        if (
            type(self.profile_generation) is not int or self.profile_generation < 0
            or type(self.depth) is not ResearchDepthV1
            or type(self.admitted_receipt_refs) is not tuple
            or len(self.admitted_receipt_refs) != len(set(self.admitted_receipt_refs))
            or type(self.metrics) is not tuple
            or any(type(metric) is not ResearchSourceMetricV1 for metric in self.metrics)
            or len({metric.name for metric in self.metrics}) != len(self.metrics)
            or (self.attention is not None and type(self.attention) is not ResearchOwnerAttentionStateV1)
        ):
            raise ContractValidationError(ReasonCode.INPUT_SCHEMA_MISMATCH, "untyped research lifecycle owner state")
        for ref in self.admitted_receipt_refs:
            _native_ident(ref)
        for ref in (self.independent_challenge_ref, self.owner_review_ref, self.retire_ref):
            if ref is not None and ref not in self.admitted_receipt_refs:
                raise ContractValidationError(ReasonCode.INPUT_OWNER_MISMATCH, "research state receipt not admitted")
        for name in ("observed_at", "expires_at", "cooldown_until"):
            if (value := getattr(self, name)) is not None:
                object.__setattr__(self, name, parse_utc(value, field_name=name))
        if self.expires_at <= self.observed_at:
            raise ContractValidationError(ReasonCode.DEADLINE_EXCEEDED, "research owner state already expired")

    def to_portable_v1(self) -> dict[str, object]:
        return json.loads(deterministic_json(self))

    @classmethod
    def from_portable_v1(cls, row: dict[str, object]) -> ResearchLifecycleOwnerStateV1:
        from dataclasses import fields

        try:
            if type(row) is not dict or set(row) != {field.name for field in fields(cls)}:
                raise TypeError
            body = dict(row)
            if type(body["admitted_receipt_refs"]) is not list or type(body["metrics"]) is not list:
                raise TypeError
            body["admitted_receipt_refs"] = tuple(body["admitted_receipt_refs"])
            body["metrics"] = tuple(ResearchSourceMetricV1(**item) for item in body["metrics"])
            body["depth"] = ResearchDepthV1(body["depth"])
            if body["attention"] is not None:
                body["attention"] = ResearchOwnerAttentionStateV1(**body["attention"])
            return cls(**body)
        except (TypeError, ValueError, KeyError) as exc:
            raise ContractValidationError(ReasonCode.EVIDENCE_PROJECTION_MISMATCH, "invalid retained research owner state") from exc


@dataclass(frozen=True, slots=True)
class ResearchLifecycleProjectionV1:
    candidate_ref: str | None
    depth: ResearchDepthV1
    state: str
    retention: str
    reason_codes: tuple[str, ...]
    metrics: tuple[ResearchSourceMetricV1, ...]
    attention: ResearchAttentionDispositionV1
    attention_channel: str | None
    attention_due_at: str | None
    expires_at: str | None

    def to_portable_v1(self) -> dict[str, object]:
        return {
            "candidate_ref": self.candidate_ref, "depth": self.depth.value, "state": self.state,
            "retention": self.retention, "reason_codes": list(self.reason_codes),
            "metrics": [
                {"name": item.name, "value": item.value, "unit": item.unit, "evidence_ref": item.evidence_ref,
                 "availability": item.availability}
                for item in self.metrics
            ],
            "attention": self.attention.value, "attention_channel": self.attention_channel,
            "attention_due_at": self.attention_due_at, "expires_at": self.expires_at,
        }

    @classmethod
    def from_portable_v1(cls, row: dict[str, object]) -> ResearchLifecycleProjectionV1:
        try:
            if type(row) is not dict or set(row) != {
                "candidate_ref", "depth", "state", "retention", "reason_codes", "metrics",
                "attention", "attention_channel", "attention_due_at", "expires_at",
            } or type(row["metrics"]) is not list or type(row["reason_codes"]) is not list:
                raise TypeError
            return cls(
                row["candidate_ref"], ResearchDepthV1(row["depth"]), row["state"], row["retention"],
                tuple(row["reason_codes"]), tuple(ResearchSourceMetricV1(**item) for item in row["metrics"]),
                ResearchAttentionDispositionV1(row["attention"]), row["attention_channel"], row["attention_due_at"],
                row["expires_at"],
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise ContractValidationError(ReasonCode.EVIDENCE_PROJECTION_MISMATCH, "invalid retained research lifecycle") from exc

    def __post_init__(self) -> None:
        if (
            type(self.depth) is not ResearchDepthV1 or type(self.attention) is not ResearchAttentionDispositionV1
            or self.state not in (
                "NO_OPPORTUNITY", "EXPIRED", "RETIRED", "COOLDOWN", "REOPENED_ON_MATERIAL_CHANGE",
                "SCOPED_ABSTENTION", "CANDIDATE_PROVISIONAL", "EVIDENCE_CHALLENGED", "OWNER_REVIEW_ELIGIBLE",
            )
            or self.retention not in ("CURRENT_CYCLE_ONLY", "RETAIN_COMPACT_CANDIDATE", "RETAIN_CONDITION_MEMORY")
            or type(self.reason_codes) is not tuple or type(self.metrics) is not tuple
            or any(type(item) is not ResearchSourceMetricV1 for item in self.metrics)
        ):
            raise ContractValidationError(ReasonCode.INPUT_SCHEMA_MISMATCH, "invalid research lifecycle projection")
        for ref in (self.candidate_ref, self.attention_channel, *self.reason_codes):
            if ref is not None:
                _native_ident(ref)
        for stamp in (self.expires_at, self.attention_due_at):
            if stamp is not None:
                parse_utc(stamp, field_name="research lifecycle clock")


_DEPTH_ORDER_V1 = tuple(ResearchDepthV1)
_LIFECYCLE_METRICS_V1 = (
    "friction_capture", "execution_dissipation", "net_power_headroom", "break_even_delay_ns",
    "edge_half_life_ns", "data_to_decision_ns", "fillable_size", "source_reliability",
    "crowding", "capacity", "safe_scaling", "realized_attribution", "counterfactual_attribution",
)
_ECONOMIC_METRIC_NAMES_V1 = frozenset((
    "friction_capture", "execution_dissipation", "net_power_headroom", "break_even_delay_ns",
    "fillable_size", "crowding", "capacity", "safe_scaling", "realized_attribution", "counterfactual_attribution",
))


def _current_research_lifecycle_owner_v1(request, now, profile, owner_state):
    if (
        type(owner_state) is ResearchLifecycleOwnerStateV1
        and owner_state.profile_ref == profile.profile_ref and owner_state.profile_generation == profile.generation
        and owner_state.candidate_ref == request.candidate.candidate_ref
        and owner_state.observed_at <= request.decision_at <= now < owner_state.expires_at
    ):
        return owner_state
    return None


def _precheck_scan_depth_v1(
    request: ResearchScanRequestV1, *, now: datetime, profile: MarketAlphaStageProfileV1,
    evidence: AgentPolicyEvidenceViewV2, owner_state: ResearchLifecycleOwnerStateV1 | None = None,
) -> tuple[ResearchDepthV1, tuple[str, ...]]:
    """Before optional work, decide the most that an admitted local budget may run."""
    from .agent_policy import _evaluate_launch_agent_evi_v2

    now = parse_utc(now, field_name="research depth decision")
    missing = ResearchDepthV1.FAST_SCREEN
    if now >= min(request.opportunity_expires_at, profile.expires_at_utc):
        return missing, (ReasonCode.DEADLINE_EXCEEDED.value,)
    state = _current_research_lifecycle_owner_v1(request, now, profile, owner_state)
    if state is None:
        return missing, ("RESEARCH_DEPTH_OWNER_STATE_UNAVAILABLE",)
    if state.retire_ref is not None or state.cooldown_until is not None and now < state.cooldown_until:
        return state.depth, ("RESEARCH_RETIRED_OR_IN_COOLDOWN",)
    if evidence.parent_cancel_ref is not None or evidence.blocking_reason_codes:
        return state.depth, ("RESEARCH_PREDECESSOR_BLOCKED",)
    budget = evidence.budget
    evi = evidence.evi_input
    if (
        budget is None or budget.profile_ref != profile.profile_ref
        or budget.effective_remaining_time_ns <= 0 or evi is None or evi.remaining_ns <= 0
        or not any(dimension in ("local_compute_units", "local_service_calls") and units > 0
                   for dimension, units in (*budget.reserved_units, *budget.available_units))
    ):
        return state.depth, ("RESEARCH_INCREMENTAL_BUDGET_UNAVAILABLE",)
    value = _evaluate_launch_agent_evi_v2(evi)
    if value is None or value <= 0:
        return state.depth, ("RESEARCH_INCREMENTAL_VALUE_UNAVAILABLE" if value is None else "RESEARCH_NONPOSITIVE_EVI",)
    if state.depth is ResearchDepthV1.STANDARD_RESEARCH and state.independent_challenge_ref is None:
        return state.depth, ("RESEARCH_INDEPENDENT_CHALLENGE_REQUIRED",)
    if state.depth is ResearchDepthV1.DEEP_CHALLENGE and state.owner_review_ref is None:
        return state.depth, ("RESEARCH_OWNER_PROPOSAL_NOT_ELIGIBLE",)
    if state.depth is ResearchDepthV1.OWNER_PROPOSAL:
        return state.depth, ("RESEARCH_NO_FURTHER_DEPTH",)
    return _DEPTH_ORDER_V1[_DEPTH_ORDER_V1.index(state.depth) + 1], ()


def _project_owner_research_attention_v1(now, expires, profile, owner_state, policy, *, review_eligible):
    dispositions = ResearchAttentionDispositionV1
    if now >= expires:
        return dispositions.EXPIRED, None, None
    attention = owner_state.attention if owner_state is not None else None
    if (
        attention is None or attention.policy_ref != profile.owner_attention_policy_ref
        or attention.owner_binding_ref not in owner_state.admitted_receipt_refs
        or now >= attention.expires_at
    ):
        return dispositions.UNSUBSCRIBED, None, None
    if attention.acknowledgement_ref in owner_state.admitted_receipt_refs:
        return dispositions.ACKNOWLEDGED, None, None
    channel = attention.primary_channel if attention.primary_available else None
    if channel is None and attention.fallback_available:
        channel = attention.fallback_channel
    critical = (
        attention.critical_control_ref in owner_state.admitted_receipt_refs
        and policy is not None
        and attention.critical_control_ref in policy.capability_receipt.evidence_refs
        and any(value in policy.fusion.required_restrictive_controls for value in ("SUBMIT_DISABLED", "KEEP_OBLIGATIONS"))
    )
    if critical:
        return dispositions.CRITICAL_BYPASS, channel, now.isoformat()
    if not review_eligible:
        return dispositions.NO_MATERIAL_UPDATE, None, None
    if channel is None:
        return dispositions.OWNER_CHANNEL_UNAVAILABLE, None, None
    if attention.quiet_until is not None and now < attention.quiet_until:
        return (dispositions.QUIET_DEFERRED, channel, attention.quiet_until.isoformat()) if attention.quiet_until < expires else (
            dispositions.EXPIRED, None, None,
        )
    if attention.immediate_review_admitted:
        return dispositions.OWNER_REVIEW, channel, now.isoformat()
    if attention.next_digest_at is not None:
        due = max(now, attention.next_digest_at)
        if due < expires:
            return dispositions.QUEUED_DIGEST, channel, due.isoformat()
    return dispositions.NO_MATERIAL_UPDATE, None, None


def _project_scan_lifecycle_v1(
    request: ResearchScanRequestV1 | None, *, now: datetime, profile: MarketAlphaStageProfileV1,
    policy: AgentPolicyEvaluationBundleV2 | _RetainedResearchPolicyV1 | None, reason_codes, origins, recipe, prior_disposition,
    previous_memory, attention_owner_state: ResearchLifecycleOwnerStateV1 | None = None,
) -> ResearchLifecycleProjectionV1:
    now = parse_utc(now, field_name="research lifecycle decision")
    missing = tuple(ResearchSourceMetricV1(name, None, None, None, "UNAVAILABLE_EXACT_OWNER_EVIDENCE")
                    for name in _LIFECYCLE_METRICS_V1)
    if request is None:
        return ResearchLifecycleProjectionV1(
            None, ResearchDepthV1.FAST_SCREEN, "NO_OPPORTUNITY", "CURRENT_CYCLE_ONLY", (), missing,
            ResearchAttentionDispositionV1.UNSUBSCRIBED, None, None, None,
        )
    owner_state = _current_research_lifecycle_owner_v1(request, now, profile, attention_owner_state)
    cutoff = min(request.opportunity_expires_at, profile.expires_at_utc)
    if owner_state is not None:
        cutoff = min(cutoff, owner_state.expires_at)
    reasons = tuple(dict.fromkeys(reason_codes))
    depth = ResearchDepthV1.FAST_SCREEN
    state = "CANDIDATE_PROVISIONAL"
    retention = "RETAIN_COMPACT_CANDIDATE"
    economic = None if policy is None else policy.fusion.economic_decision_receipt_ref_or_explicit_absence
    owner_receipts = () if owner_state is None else owner_state.admitted_receipt_refs
    if now >= cutoff:
        state, retention = "EXPIRED", "CURRENT_CYCLE_ONLY"
    elif owner_state is not None and owner_state.retire_ref is not None:
        state = "RETIRED"
    elif prior_disposition is ResearchRetestDispositionV1.SUPPRESSED or (
        owner_state is not None and owner_state.cooldown_until is not None and now < owner_state.cooldown_until
    ):
        state, retention = "COOLDOWN", "RETAIN_CONDITION_MEMORY"
    elif prior_disposition is ResearchRetestDispositionV1.RETEST and previous_memory is not None:
        state = "REOPENED_ON_MATERIAL_CHANGE"
    elif reasons:
        state, retention = "SCOPED_ABSTENTION", "RETAIN_CONDITION_MEMORY"
    elif owner_state is not None and policy is not None and policy.budgets.research_disposition == "CONTINUE_OWNER_RESEARCH_REQUEST":
        depth = owner_state.depth
        if recipe is not None and recipe.selected and depth is ResearchDepthV1.FAST_SCREEN:
            depth = ResearchDepthV1.STANDARD_RESEARCH
        elif depth is ResearchDepthV1.STANDARD_RESEARCH and owner_state.independent_challenge_ref in owner_receipts:
            depth, state = ResearchDepthV1.DEEP_CHALLENGE, "EVIDENCE_CHALLENGED"
        elif (
            depth is ResearchDepthV1.DEEP_CHALLENGE and economic in owner_receipts
            and policy.fusion.action_disposition == "CONTINUE_NO_EFFECT"
            and owner_state.owner_review_ref in owner_receipts
        ):
            depth, state = ResearchDepthV1.OWNER_PROPOSAL, "OWNER_REVIEW_ELIGIBLE"
    accepted_origins = {origin.origin_ref for origin in origins}
    metrics = {item.name: item for item in missing}
    decision_ns = _native_utc_nanoseconds(request.decision_at.isoformat())
    latest = max(
        (origin for origin in origins if type(origin.observation_ns) is int and 0 <= origin.observation_ns <= decision_ns),
        key=lambda origin: (origin.observation_ns, origin.origin_ref), default=None,
    )
    if latest is not None:
        metrics["data_to_decision_ns"] = ResearchSourceMetricV1(
            "data_to_decision_ns", str(decision_ns - latest.observation_ns), "ns", latest.origin_ref, "SOURCE_BOUND",
        )
    if owner_state is not None:
        for value in owner_state.metrics:
            if value.name not in metrics or value.availability != "SOURCE_BOUND":
                continue
            if value.name in _ECONOMIC_METRIC_NAMES_V1:
                if value.evidence_ref != economic or economic not in owner_receipts:
                    continue
            elif value.evidence_ref not in accepted_origins:
                continue
            metrics[value.name] = value
    attention, channel, due = _project_owner_research_attention_v1(
        now, cutoff, profile, owner_state, policy, review_eligible=state == "OWNER_REVIEW_ELIGIBLE",
    )
    return ResearchLifecycleProjectionV1(
        request.candidate.candidate_ref, depth, state, retention, reasons, tuple(metrics.values()),
        attention, channel, due, cutoff.isoformat(),
    )
