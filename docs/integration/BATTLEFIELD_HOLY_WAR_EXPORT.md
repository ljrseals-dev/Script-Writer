# Battlefield - Holy War: Script-Writer export adapter

This is a development-time export tool. It does not add Script-Writer as a runtime dependency
of Battlefield - Holy War and does not call a language-model service.

## Important boundary

The existing MUSE-GM writing-room artifacts are Markdown deliverables. They are not typed
Game-Chatbot cards. This adapter therefore does **not** guess or extract a RoleCard, PlotCard,
or EnemyCard from prose. A writer must supply a structured JSON payload that matches the
Game-Chatbot v1 card schema.

The exporter requires both:
1. a MUSE-GM `session.json` containing a recorded approved configuration; and
2. a direct CLI confirmation, `--confirm-human-approval`, for this exact export action.

The `--approved-by` value is a self-declared operator label, not an authenticated identity.
The generated approval metadata is therefore an auditable declaration, not a cryptographic
signature. A downstream importer must still validate the strict JSON Schema and preserve
the approval record.

## Example

From the Script-Writer repository root:

```bash
python -m muse_gm.narrative_interchange \
  --session runs/SESSION_ID/session.json \
  --payload narrative_cards/protagonist.json \
  --type role_card \
  --title "Battlefield - Holy War Protagonist" \
  --approved-by "writer" \
  --confirm-human-approval \
  --out exports/bwh-protagonist.v1.json
```

Supported card types: `role_card`, `plot_card`, `enemy_card`.

The exporter records the current full Git commit, repository-relative source path, and SHA-256
of the exact input bytes. It refuses payload files outside the repository, non-object JSON,
non-finite JSON numbers, missing session approval, and overwriting an existing output file.

## Validation

Run `python -m pytest tests/test_muse_narrative_interchange.py -q`. Tests are authored but have
not yet been run in this integration session.
