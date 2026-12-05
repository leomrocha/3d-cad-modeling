# Standalone material source download

Run the [command](../scripts/material_catalogue_cli.py) with Python 3.12 from the installed skill directory. Select one source ID, resource ID and resource release from the [source directory](materials-catalogue-sources.md). Use `UNKNOWN` when the resource entry has no release. Select the local catalogue directory during setup and use that directory as the destination for each command.

```sh
python3 -B scripts/material_catalogue_cli.py fetch \
  --source SOURCE_ID --resource RESOURCE_ID --release RELEASE \
  --destination CATALOGUE_DIRECTORY
```

The `fetch` command opens the selected direct resource URL. For a publisher or manual route, follow the returned publisher location and manual procedure. For an original already available locally, use `register`.

```sh
python3 -B scripts/material_catalogue_cli.py register \
  --source SOURCE_ID --resource RESOURCE_ID --release RELEASE \
  --destination CATALOGUE_DIRECTORY --file ORIGINAL_FILE
```

Both operations retain the original bytes and record the original filename, publisher URL, source ID, resource ID, release, acquisition time, byte count and SHA-256. A completed download also records its response URL and available response headers. If the publisher supplies a checksum, acquisition verifies it before saving the original. The manifest stores the original path relative to the catalogue directory. Older manifests with absolute paths require the recorded original to remain accessible at that path inside the catalogue directory.

Successful registration returns exit status `0` and reports the saved path, SHA-256 and manifest path. A release or size conflict returns exit status `1` with the saved path and details. A final manifest write failure also returns exit status `1` with the saved path. After correcting that error, retry with `register`, the reported saved path as `--file`, and the same source, resource, release and destination. The retry preserves the pending acquisition metadata. A pending acquisition record error occurs before the original is saved. After correcting that error, repeat the original command.
