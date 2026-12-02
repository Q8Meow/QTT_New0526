"""Stack generator facade."""

from __future__ import annotations

from dataclasses import dataclass

from ..qku_computation_control_plane.context import _native_ident
from ..qku_computation_control_plane.contextual_computability import (
    FrozenContextualComputabilityResolverV1,
)
from ..qku_computation_control_plane.errors import ContractValidationError, ReasonCode
from ..qku_computation_control_plane.implementation_registry import CURRENT_IMPLEMENTATION_REGISTRY
from ..qku_computation_control_plane.input_resolver import CanonicalOwnerPacketRegistryV1
from ..qku_computation_control_plane.models import ComputationExecutionContextV1
from ..qku_computation_control_plane.parameter_policy import MarketAlphaStageProfileV1

from .models import GENERATED_DIR, read_jsonl


def preview_rows() -> list[dict[str, object]]:
    return read_jsonl(GENERATED_DIR / "tmp_previews.jsonl")


def topk_rows() -> list[dict[str, object]]:
    return read_jsonl(GENERATED_DIR / "topk.jsonl")


@dataclass(frozen=True, slots=True)
class ResearchRecipeCandidateV1:
    math_id: str
    implementation_version: str
    role: str
    input_lock_ref: str
    origin_ref: str

    def __post_init__(self) -> None:
        for value in (self.math_id, self.implementation_version, self.role, self.input_lock_ref, self.origin_ref):
            _native_ident(value)

    @property
    def component_key(self) -> tuple[str, str, str]:
        return self.math_id, self.implementation_version, self.role


@dataclass(frozen=True, slots=True)
class ResearchRecipeV1:
    profile_ref: str
    profile_generation: int
    input_lock_ref: str
    slot_cap: int
    considered: int
    selected: tuple[tuple[str, str, str], ...]
    retained_origins: tuple[tuple[tuple[str, str, str], tuple[str, ...]], ...]
    rejected: tuple[tuple[tuple[str, str, str], str, str], ...]
    pruned: tuple[tuple[str, str, str], ...]


def _select_research_recipe_v1(
    candidates: tuple[ResearchRecipeCandidateV1, ...],
    *,
    profile: MarketAlphaStageProfileV1,
    context: ComputationExecutionContextV1,
    input_lock_ref: str,
    owner_registry: CanonicalOwnerPacketRegistryV1,
    policy_priorities: tuple[tuple[tuple[str, str, str], int], ...],
) -> ResearchRecipeV1:
    """Select one bounded frontier using the registered context, never materializing a stack universe."""
    _native_ident(input_lock_ref)
    if (
        type(profile) is not MarketAlphaStageProfileV1
        or type(context) is not ComputationExecutionContextV1
        or type(owner_registry) is not CanonicalOwnerPacketRegistryV1
        or type(candidates) is not tuple
        or len(candidates) > profile.max_recipe_inputs
        or any(type(row) is not ResearchRecipeCandidateV1 for row in candidates)
        or type(policy_priorities) is not tuple
        or len(policy_priorities) > profile.max_recipe_inputs
    ):
        raise ContractValidationError(ReasonCode.BUDGET_EXCEEDED, "unbounded or unowned research recipe")
    priorities = {}
    for key, priority in policy_priorities:
        if type(key) is not tuple or len(key) != 3 or type(priority) is not int or key in priorities:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "invalid research component priority")
        for value in key:
            _native_ident(value)
        priorities[key] = priority

    resolved = {}
    origins: dict[tuple[str, str, str], set[str]] = {}
    rejected = set()
    for row in candidates:
        key = row.component_key
        implementation = CURRENT_IMPLEMENTATION_REGISTRY.get(row.math_id)
        if row.input_lock_ref != input_lock_ref:
            reason = ReasonCode.INPUT_SCOPE_MISMATCH.value
        elif implementation is None or row.implementation_version != implementation.contract.specification_version:
            reason = ReasonCode.UNKNOWN_IMPLEMENTATION.value
        elif key not in priorities:
            reason = ReasonCode.PARAMETER_OWNER_MISSING.value
        elif not profile.max_recipe_slots:
            reason = ReasonCode.BUDGET_EXCEEDED.value
        else:
            if row.math_id not in resolved:
                result = FrozenContextualComputabilityResolverV1.resolve(
                    row.math_id, context=context, owner_registry=owner_registry
                )
                dimensions = (result.resolution.specification, result.resolution.fixture, result.resolution.context)
                resolved[row.math_id] = next(
                    (blocker.value for dimension in dimensions for blocker in dimension.blocker_codes),
                    None,
                )
            reason = resolved[row.math_id]
        if reason is None:
            origins.setdefault(key, set()).add(row.origin_ref)
        else:
            rejected.add((key, row.origin_ref, reason))

    ranked = sorted(origins, key=lambda key: (-priorities[key], key))
    selected = tuple(ranked[:profile.max_recipe_slots])
    return ResearchRecipeV1(
        profile_ref=profile.profile_ref,
        profile_generation=profile.generation,
        input_lock_ref=input_lock_ref,
        slot_cap=profile.max_recipe_slots,
        considered=len(candidates),
        selected=selected,
        retained_origins=tuple((key, tuple(sorted(origins[key]))) for key in selected),
        rejected=tuple(sorted(rejected)),
        pruned=tuple(ranked[profile.max_recipe_slots:]),
    )
