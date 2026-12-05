from . import _helpers


def test_ephemeral_temp_manifest_and_dump_receipt_exist() -> None:
    manifest = _helpers.read_jsonl("tmp_manifest.jsonl")[0]
    dump = _helpers.read_jsonl("dump_rec.jsonl")[0]

    assert _helpers.TMP_RUN_DIR.is_dir()
    assert (_helpers.TMP_RUN_DIR / "manifest.json").is_file()
    assert manifest["persistent_full_cartesian_grid_flag"] is False
    assert dump["full_cartesian_grid_written_flag"] is False
    assert dump["retained_topk_preview_rows"] == len(_helpers.read_jsonl("topk.jsonl"))
