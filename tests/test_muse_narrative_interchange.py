import json
from pathlib import Path

import pytest

from muse_gm.narrative_interchange import ExportError, build_envelope, write_envelope


def _inputs(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".git").mkdir()
    payload = root / "role.json"
    payload.write_text(json.dumps({
        "id": "hero-01",
        "name": "Hero",
        "function": "Protagonist",
        "want": "Protect",
        "need": "Trust",
        "wound": "Loss",
        "lie": "Alone is safe",
        "verb": "Protects",
        "cost": "Trust",
        "arc": {"start_state": "Alone", "turning_state": "Accepts help", "end_state": "Leads"},
        "mechanical_expression": "Calls allies",
    }), encoding="utf-8")
    session = tmp_path / "session.json"
    session.write_text(json.dumps({
        "session": "session_12345678",
        "approved": {"row_id": "S1-H1", "approved_at_utc": "2026-12-14T00:00:00Z"},
    }), encoding="utf-8")
    return root, payload, session


def _fake_git(monkeypatch):
    import subprocess

    class Result:
        def __init__(self, stdout):
            self.stdout = stdout

    def fake_run(args, **kwargs):
        if args[1:3] == ["rev-parse", "HEAD"]:
            return Result("a" * 40 + "\n")
        if args[1] == "show":
            relative_path = args[2].split(":", 1)[1]
            return Result((Path(kwargs["cwd"]) / relative_path).read_bytes())
        raise AssertionError(f"unexpected git command: {args}")

    monkeypatch.setattr(subprocess, "run", fake_run)


def test_build_envelope_requires_explicit_human_confirmation(tmp_path, monkeypatch):
    root, payload, session = _inputs(tmp_path)
    _fake_git(monkeypatch)
    with pytest.raises(ExportError, match="confirm-human-approval"):
        build_envelope(payload_path=payload, session_path=session, artifact_type="role_card",
                       title="Hero", approved_by="operator", confirm_human_approval=False,
                       repo_root=root)


def test_build_envelope_preserves_hash_and_approval_provenance(tmp_path, monkeypatch):
    import hashlib

    root, payload, session = _inputs(tmp_path)
    _fake_git(monkeypatch)
    envelope = build_envelope(payload_path=payload, session_path=session, artifact_type="role_card",
                              title="Hero", approved_by="writer", confirm_human_approval=True,
                              repo_root=root)
    assert envelope["schema_version"] == "1.0.0"
    assert envelope["review"]["status"] == "approved"
    assert envelope["review"]["approval_method"] == "human_application_action"
    assert envelope["source"]["sha256"] == hashlib.sha256(payload.read_bytes()).hexdigest()
    assert envelope["source"]["path"] == "role.json"
    assert envelope["source"]["commit"] == "a" * 40


def test_build_envelope_rejects_unapproved_session(tmp_path, monkeypatch):
    root, payload, session = _inputs(tmp_path)
    session.write_text(json.dumps({"session": "session_12345678", "approved": None}), encoding="utf-8")
    _fake_git(monkeypatch)
    with pytest.raises(ExportError, match="no human-approved"):
        build_envelope(payload_path=payload, session_path=session, artifact_type="role_card",
                       title="Hero", approved_by="writer", confirm_human_approval=True, repo_root=root)


def test_write_envelope_refuses_overwrite(tmp_path):
    target = tmp_path / "out.json"
    target.write_text("existing", encoding="utf-8")
    with pytest.raises(ExportError, match="overwrite"):
        write_envelope({"schema_version": "1.0.0"}, target)
