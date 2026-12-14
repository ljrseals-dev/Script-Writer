"""Human-gated exporter for Game-Chatbot Narrative Interchange v1.

The exporter does not infer typed cards from prose. A writer supplies a structured
role_card, plot_card, or enemy_card JSON payload and explicitly confirms export.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ARTIFACT_TYPES = {"role_card", "plot_card", "enemy_card"}
REPOSITORY = "ljrseals-dev/Script-Writer"


class ExportError(ValueError):
    """Raised when export preconditions or source data are invalid."""


def _reject_constant(value: str) -> None:
    raise ExportError(f"non-finite JSON number is not allowed: {value}")


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ExportError(f"cannot read JSON file {path}: {exc}") from exc


def _git_commit(repo_root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_root,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ExportError(f"cannot determine source Git commit: {exc}") from exc
    commit = result.stdout.strip()
    if len(commit) != 40 or any(ch not in "0123456789abcdef" for ch in commit):
        raise ExportError("Git returned an invalid full commit SHA")
    return commit


def _verify_committed_blob(repo_root: Path, commit: str, relative_path: str, digest: str) -> None:
    try:
        result = subprocess.run(
            ["git", "show", f"{commit}:{relative_path}"],
            cwd=repo_root,
            check=True,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ExportError("payload must exist in the recorded Git commit; commit it before export") from exc
    committed_digest = hashlib.sha256(result.stdout).hexdigest()
    if committed_digest != digest:
        raise ExportError("payload bytes differ from the recorded Git commit; commit changes before export")


def build_envelope(
    *,
    payload_path: Path,
    session_path: Path,
    artifact_type: str,
    title: str,
    approved_by: str,
    confirm_human_approval: bool,
    repo_root: Path,
) -> dict[str, Any]:
    """Build an envelope without writing it; approval is a direct CLI action."""
    if artifact_type not in ARTIFACT_TYPES:
        raise ExportError(f"unsupported artifact type: {artifact_type}")
    if not title.strip() or len(title) > 200:
        raise ExportError("title must contain 1..200 characters")
    if not approved_by.strip() or len(approved_by) > 128:
        raise ExportError("--approved-by must contain 1..128 characters")
    if not confirm_human_approval:
        raise ExportError("explicit --confirm-human-approval is required")

    root = repo_root.resolve()
    source = payload_path.resolve()
    try:
        relative_source = source.relative_to(root).as_posix()
    except ValueError as exc:
        raise ExportError("payload source must be inside the Script-Writer repository") from exc
    if not source.is_file():
        raise ExportError(f"payload source is not a regular file: {source}")

    session = _load_json(session_path)
    if not isinstance(session, dict) or not isinstance(session.get("approved"), dict):
        raise ExportError("session has no human-approved MUSE configuration")
    approval = session["approved"]
    if not approval.get("row_id") or not approval.get("approved_at_utc"):
        raise ExportError("session approval record is incomplete")
    if not isinstance(session.get("session"), str) or not session["session"]:
        raise ExportError("session identifier is missing")

    payload_bytes = source.read_bytes()
    try:
        payload = json.loads(payload_bytes.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ExportError(f"payload is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ExportError("payload must be a JSON object")

    digest = hashlib.sha256(payload_bytes).hexdigest()
    commit = _git_commit(root)
    _verify_committed_blob(root, commit, relative_source, digest)
    source_id = payload.get("id")
    source_record: dict[str, str] = {
        "repository": REPOSITORY,
        "commit": commit,
        "path": relative_source,
        "sha256": digest,
    }
    if isinstance(source_id, str) and source_id:
        source_record["source_artifact_id"] = source_id

    now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    return {
        "schema_version": "1.0.0",
        "artifact_id": f"sw:{artifact_type}:{digest[:16]}",
        "artifact_type": artifact_type,
        "title": title,
        "source": source_record,
        "review": {
            "status": "approved",
            "approved_by": approved_by.strip(),
            "approved_at_utc": now,
            "approval_method": "human_application_action",
            "review_notes": (
                "Export explicitly confirmed by the named operator. "
                "The operator identity is self-declared by this CLI."
            ),
        },
        "payload": payload,
    }


def write_envelope(envelope: dict[str, Any], output_path: Path) -> None:
    """Write once, atomically; refuse to overwrite an existing artifact."""
    output = output_path.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise ExportError(f"refusing to overwrite existing output: {output}")
    data = json.dumps(envelope, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=output.parent, prefix=output.name + ".", suffix=".tmp",
            delete=False,
        ) as stream:
            temp_name = stream.name
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        Path(temp_name).replace(output)
    except OSError as exc:
        raise ExportError(f"cannot write interchange artifact: {exc}") from exc
    finally:
        if temp_name and Path(temp_name).exists():
            Path(temp_name).unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=Path, help="MUSE-GM session.json")
    parser.add_argument("--payload", required=True, type=Path, help="structured card JSON inside this repository")
    parser.add_argument("--type", required=True, choices=sorted(ARTIFACT_TYPES), dest="artifact_type")
    parser.add_argument("--title", required=True)
    parser.add_argument("--approved-by", required=True, help="operator label; self-declared")
    parser.add_argument("--confirm-human-approval", action="store_true",
                        help="explicitly approve this export action")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    try:
        envelope = build_envelope(
            payload_path=args.payload,
            session_path=args.session,
            artifact_type=args.artifact_type,
            title=args.title,
            approved_by=args.approved_by,
            confirm_human_approval=args.confirm_human_approval,
            repo_root=args.repo_root,
        )
        write_envelope(envelope, args.out)
    except ExportError as exc:
        print(f"export refused: {exc}", file=sys.stderr)
        return 2
    print(f"exported {envelope['artifact_id']} -> {args.out}")
    print(f"source sha256: {envelope['source']['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
