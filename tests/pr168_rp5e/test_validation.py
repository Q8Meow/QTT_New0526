def test_rp5e_validator_accepts_generated_artifacts(rp5e_validation_result) -> None:
    result = rp5e_validation_result
    assert result["validation"] == "PR168_RP5E_STACK_GENERATOR_OK"
    assert result["runtime_stack_preview_rows"] == 52
    assert result["retained_topk_preview_rows"] == 50
