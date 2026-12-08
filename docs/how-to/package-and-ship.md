# Package and ship

The distributable is what a lab downloads: the bundle, the images it points at, the licence,
the card and the citation — and not the sealed answers. This page builds it and checks it.

## 1. Refresh the case list

```bash
python3 scripts/export_eval.py
```

Writes `evals/meter-eval.jsonl` from `public/data/run.json`, one case per line. The
packaging step refuses to build when the two disagree item for item, so this comes first.

## 2. Build the tarball

```bash
python3 scripts/package.py
```

| Flag | Default | Meaning |
|---|---|---|
| `--out` | `dist/meter-1.tar.gz` | the archive |
| `--version` | `1` | version stamped into the manifest and the archive name |
| `--check` | off | build twice and assert the two manifests agree |

The manifest lands beside the archive as `dist/manifest.json`. Read it before you ship:

```bash
python3 - <<'PY'
import json
m = json.load(open("dist/manifest.json"))
print(m["pack_id"], m["version"], m["counts"])
print("archive", m["archive"])
PY
```

## 3. Prove the archive is what you think it is

```bash
tar -tzf dist/meter-1.tar.gz | head -20
tar -tzf dist/meter-1.tar.gz | grep -c '\.png$'
tar -tzf dist/meter-1.tar.gz | grep -E 'holdout|audit-key' || echo "no sealed material"
```

Three things must hold, and each has a test:

- every published image is in the archive (`pytest tests/test_packaging.py -q`);
- no sealed item and no audit key is inside;
- the case list in the archive matches the bundle case for case.

## 4. Rebuild determinism of the package

```bash
python3 scripts/package.py --check
```

`--check` builds twice and asserts the manifests agree. If they do not, the archive carries a
timestamp or a filesystem-order dependency, and a lab cannot reproduce the download.

## 5. Ship

Publish the archive, the manifest and the SHA-256 of the archive together:

```bash
sha256sum dist/meter-1.tar.gz
```

A lab should be able to take the archive, compute that hash, unpack it, score with the
recorded prompt version and land on the same numbers. Anything less is not reproducible.

## 6. Publish the copies the console serves

```bash
make downloads
```

Copies the case list, the manifest, the card, the citation and the licence into
`public/downloads/`, which the console serves at `/downloads/…` and which is committed with the
tree, so a lab can download them from the deployed site without a clone. The archive itself
stays in `dist/`: it is a build of what is already here, and the page states its size and
points at its sha256 in `manifest.json`. `tests/test_packaging.py` fails when a published copy
stops matching the source it stands for.

## What is deliberately not in the archive

| Excluded | Why |
|---|---|
| `worker/holdout/` | the sealed arm is only useful if a lab cannot see it |
| `data/audit/audit-key.json` | a published key makes the audit pointless |
| `worker/.cache/eval/` | quotas, prices and raw replies are run state |
| `public/data/audit/audit-grade.json` | one lab's audit result is not part of the pack |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `package.py` refuses to build | the case list and the bundle disagree | `python3 scripts/export_eval.py` |
| the archive has no images | `--out` pointed at a temp dir without the images | rebuild with the defaults or pass the same image root the bundle names |
| `--check` fails | the manifest carries a clock or a directory listing order | find the field and make it content-derived |
| a lab reports a different item count | they unpacked an older version | compare `manifest.pack_id` with `run.pack.id` |
