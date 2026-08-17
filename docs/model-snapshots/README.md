# Content model snapshots

Each run of `scripts/snapshot_model.py` writes `<UTC-timestamp>.json` here.

Compare iterations after a CLI import or a curated promote:

```bash
python3 scripts/snapshot_model.py
```

The script prints added/removed types, field fingerprint changes, and published entry counts vs the previous file.

Do not commit CMA tokens. Snapshot JSON is structure-only (type ids, field names, counts). Omit `spaceId` from anything you share if it identifies a private test space.
