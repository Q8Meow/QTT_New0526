from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from typing import Any

import pytest

from . import _helpers


@pytest.fixture(scope="session", autouse=True)
def rp5e_validation_result(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[dict[str, Any]]:
    from src.qtt.stage1_prediction_markets.pr168_rp5e_stack_generator import runner
    from src.qtt.stage1_prediction_markets.pr168_rp5e_stack_generator.validator import (
        RP5EValidationError,
        run_validation,
    )

    configured_basetemp = request.config.getoption("basetemp")
    # Use the native runner's external basetemp when supplied. Standalone pytest
    # configures a checkout-local basetemp, so these generated files go in system temp.
    fixture_parent = None
    if configured_basetemp and not Path(configured_basetemp).resolve().is_relative_to(_helpers.REPO_ROOT):
        fixture_parent = tmp_path_factory.getbasetemp()
    with TemporaryDirectory(prefix="rp5e-", dir=fixture_parent) as temp:
        output_root = Path(temp).resolve()
        artifacts = runner.GeneratedArtifacts(_helpers.REPO_ROOT, output_root, fresh_families=("rp5e",))
        generated = artifacts.output(_helpers.ART_DIR)
        temp_run = artifacts.output(_helpers.TMP_RUN_DIR)
        if _helpers.ART_DIR.is_dir():
            copytree(_helpers.ART_DIR, generated)

        def fixture_artifacts(requested_root: Path | None):
            assert requested_root == output_root
            return artifacts

        # RP5E is the writer in this fixture. Its RP5D inputs are the published
        # artifacts in the checkout, as in ordinary standalone validation.
        with artifacts.activate(), pytest.MonkeyPatch.context() as patch:
            patch.setattr(runner, "validation_artifacts", fixture_artifacts)
            try:
                result = run_validation(validation_generated_root=output_root)
            except (FileNotFoundError, RP5EValidationError):
                report = runner.run_layer(offline=True, fixture="sample", max_stacks=1000, dump_temp=True,
                                          validation_generated_root=output_root)
                assert report["runtime_stack_preview_rows"] > 0
                assert report["retained_topk_preview_rows"] > 0
                result = run_validation(validation_generated_root=output_root)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(_helpers, "ART_DIR", generated)
            patch.setattr(_helpers, "TMP_RUN_DIR", temp_run)
            yield result
