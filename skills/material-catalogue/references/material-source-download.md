# Standalone material source download

Run the [command](../scripts/material_catalogue_cli.py) with Python 3.12 from the installed skill directory. Select one source ID and resource ID from the [source directory](materials-catalogue-sources.md). The resource ID selects the URL. Give the release of the file at that URL, or `UNKNOWN` when the resource entry has no release. Select the local catalogue directory during setup and use that directory as the destination for each command.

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

Both operations retain the original bytes and record the original filename, publisher URL, source ID, resource ID, release, acquisition time, byte count and SHA-256. A completed download also records its response URL and available response headers. Acquisition verifies any checksum published for the selected file before saving it. The manifest stores the original path relative to the catalogue directory. Older manifests with absolute paths require the recorded original to remain accessible at that path inside the catalogue directory.

Successful registration returns exit status `0` and reports the saved path, SHA-256 and manifest path. A release or size conflict returns exit status `1` with the saved path and details. A final manifest write failure also returns exit status `1` with the saved path. After correcting that error, retry with `register`, the reported saved path as `--file`, and the same source, resource, release and destination. The retry preserves the pending acquisition metadata. A pending acquisition record error occurs before the original is saved. After correcting that error, repeat the original command.

## Register a file from another publisher release

Use the publisher's acquisition procedure for the specific file. For a file already present locally, the existing Python registration interface accepts a `Resource` describing the file. Keep the listed resource ID for its file role, such as `soil` or `base-classes`. Give the file's actual publisher URL and release. A separate URL for the CLI requires a way to select that URL and supply its artifact metadata.

```python
from dataclasses import replace
from pathlib import Path
from scripts.material_catalogue import load_catalogue
from scripts.material_catalogue_download import register_original

listed = load_catalogue().get_resource(source_id, resource_id)
artifact = replace(
    listed,
    url=publisher_url,
    release=publisher_release,
    filename=published_filename,
    size_bytes=published_size,
    checksum_algorithm=published_checksum_algorithm,
    checksum=published_checksum,
)
result = register_original(
    source_id=source_id, resource=artifact, release=artifact.release,
    file=Path(original_file), destination=Path(catalogue_directory),
)
```

Use `None` for optional publisher metadata unavailable for that file. Registration calculates the local byte count and SHA-256. The saved manifest supplies the release and URL for extraction and review after a directory listing changes.
