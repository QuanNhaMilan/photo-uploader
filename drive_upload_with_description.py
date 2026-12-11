#!/usr/bin/env python3
"""
drive_upload_with_description.py

Uploads media files to Google Drive, setting each file's Drive
"description" property directly from its Google-Takeout-style
".supplemental-metadata.json" sidecar file.

Works with any media type (jpg, png, webp, heic, mp4, mov, gif, etc.).

One-time setup:
1. Create a Google Cloud project and enable the "Google Drive API".
2. Create an OAuth Client ID (type: "Desktop app"), download the JSON,
   rename it to `credentials.json`, and place it in the project root.
3. pip install -r requirements.txt
"""

import argparse
import json
import mimetypes
import re
import sys
from pathlib import Path

FILENAME_PATTERN = re.compile(
    r"^(?P<base>.+)\.(?P<ext>[^.]+)\.supplemental-metadata\.json$",
    re.IGNORECASE,
)

URL_PATTERN = re.compile(r"^https?://", re.IGNORECASE)
SEPARATOR_PATTERN = re.compile(r"[|\u2022]")

SCOPES = ["https://www.googleapis.com/auth/drive.file"]


def normalize_description(description: str) -> str:
    if description is None:
        return "none"
    description = description.strip()
    if not description:
        return "none"

    tokens = []
    for raw_part in SEPARATOR_PATTERN.split(description):
        part = raw_part.strip()
        if not part:
            continue
        if URL_PATTERN.match(part):
            token = part
        else:
            token = part.lower()
            token = re.sub(r"\s+", "_", token)
        tokens.append(token)

    return " ".join(tokens) if tokens else "none"


def find_metadata_files(root: Path, recursive: bool):
    pattern = "*.supplemental-metadata.json"
    candidates = root.rglob(pattern) if recursive else root.glob(pattern)
    for path in candidates:
        if FILENAME_PATTERN.match(path.name):
            yield path


def load_log(log_path: Path) -> dict:
    if log_path.exists():
        try:
            return json.loads(log_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def save_log(log_path: Path, log: dict):
    log_path.write_text(json.dumps(log, indent=2), encoding="utf-8")


def get_drive_service(account_label: str):
    """Lazily import & authenticate—only needed for real uploads, not --dry-run.
    `account_label` keeps separate saved OAuth sessions per Google account.
    """
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    token_path = Path(f"token_{account_label}.json")
    creds_path = Path("credentials.json")

    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not creds_path.exists():
                print(
                    "ERROR: credentials.json not found. Follow the setup instructions "
                    "in README.md to create your Google Cloud OAuth credentials.",
                    file=sys.stderr,
                )
                sys.exit(1)
            flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), SCOPES)
            print(f"\nA browser window will open - please log in as the '{account_label}' account.\n")
            creds = flow.run_local_server(port=0)
        token_path.write_text(creds.to_json(), encoding="utf-8")

    return build("drive", "v3", credentials=creds)


def get_or_create_drive_folder(service, name: str, parent_id, cache: dict):
    """Find (or create) a Drive folder named `name` under `parent_id`.
    Caches results within this run to minimize API calls.
    """
    cache_key = (parent_id, name)
    if cache_key in cache:
        return cache[cache_key]

    safe_name = name.replace("\\", "\\\\").replace("'", "\\'")
    query = (
        f"name = '{safe_name}' and mimeType = 'application/vnd.google-apps.folder' "
        f"and trashed = false"
    )
    if parent_id:
        query += f" and '{parent_id}' in parents"
    else:
        query += " and 'root' in parents"

    results = service.files().list(q=query, fields="files(id, name)", spaces="drive").execute()
    matches = results.get("files", [])

    if matches:
        folder_id = matches[0]["id"]
    else:
        metadata = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
        if parent_id:
            metadata["parents"] = [parent_id]
        created = service.files().create(body=metadata, fields="id").execute()
        folder_id = created["id"]

    cache[cache_key] = folder_id
    return folder_id


def resolve_drive_parent_id(service, relative_dir: Path, base_parent_id, cache: dict):
    """Walks a local relative path (e.g. '2025/vacation/photos') and returns
    the Drive folder ID for the matching nested folder path under base_parent_id.
    """
    parent_id = base_parent_id
    for part in relative_dir.parts:
        parent_id = get_or_create_drive_folder(service, part, parent_id, cache)
    return parent_id


def upload_file(service, media_path: Path, description: str, folder_id: str | None):
    from googleapiclient.http import MediaFileUpload

    mime_type, _ = mimetypes.guess_type(str(media_path))
    if mime_type is None:
        mime_type = "application/octet-stream"

    file_metadata = {"name": media_path.name}
    if description != "none":
        file_metadata["description"] = description
    if folder_id:
        file_metadata["parents"] = [folder_id]

    media = MediaFileUpload(str(media_path), mimetype=mime_type, resumable=True)

    request = service.files().create(body=file_metadata, media_body=media, fields="id")
    response = None
    while response is None:
        _status, response = request.next_chunk()
    return response.get("id")


def main():
    parser = argparse.ArgumentParser(
        description="Upload media files to Google Drive with description auto-filled from sidecar metadata."
    )
    parser.add_argument("input_dir", type=str, help="Folder containing the files")
    parser.add_argument("--recursive", "-r", action="store_true", help="Include subfolders")
    parser.add_argument(
        "--drive-folder-id",
        type=str,
        default=None,
        help="Optional Drive folder ID to upload into. Omit to upload to Drive root (My Drive).",
    )
    parser.add_argument(
        "--account",
        type=str,
        default="default",
        help="Label for which Google account to use (e.g. 'personal', 'work'). "
        "Each label keeps its own saved login (token_<label>.json). Defaults to 'default'.",
    )
    parser.add_argument(
        "--mirror-structure",
        action="store_true",
        help="Recreate your local subfolder structure on Drive (under --drive-folder-id or root). "
        "Only meaningful with --recursive.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview what would be uploaded/set, without contacting Google or needing credentials.",
    )
    args = parser.parse_args()

    root = Path(args.input_dir)
    if not root.is_dir():
        print(f"Error: '{root}' is not a directory.", file=sys.stderr)
        sys.exit(1)

    metadata_files = sorted(find_metadata_files(root, args.recursive))
    if not metadata_files:
        print("No matching supplemental-metadata.json files found.", file=sys.stderr)
        return

    log_path = root / f"upload_log_{args.account}.json"
    log = {} if args.dry_run else load_log(log_path)

    service = None
    if not args.dry_run:
        service = get_drive_service(args.account)

    uploaded_count = 0
    skipped_count = 0
    error_count = 0
    folder_cache = {}

    for meta_path in metadata_files:
        match = FILENAME_PATTERN.match(meta_path.name)
        base_name = match.group("base")
        ext = match.group("ext")
        media_path = meta_path.parent / f"{base_name}.{ext}"

        if not media_path.exists():
            print(f"SKIP (media file not found): expected {media_path.name}")
            skipped_count += 1
            continue

        media_key = str(media_path.resolve())
        relative_dir = media_path.parent.relative_to(root)

        if not args.dry_run and media_key in log:
            print(f"SKIP (already uploaded, Drive ID {log[media_key]}): {media_path.name}")
            skipped_count += 1
            continue

        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            print(f"SKIP (bad JSON) {meta_path.name}: {e}")
            error_count += 1
            continue

        description = normalize_description(data.get("description", ""))

        if args.dry_run:
            desc_display = description if description != "none" else "(no description set)"
            dest_display = (
                str(relative_dir)
                if args.mirror_structure and str(relative_dir) != "."
                else "(destination root)"
            )
            print(
                f"[DRY RUN] Would upload: {media_path.name}  |  "
                f"description: {desc_display}  |  Drive folder: {dest_display}"
            )
            continue

        try:
            if args.mirror_structure and str(relative_dir) != ".":
                target_folder_id = resolve_drive_parent_id(
                    service, relative_dir, args.drive_folder_id, folder_cache
                )
            else:
                target_folder_id = args.drive_folder_id

            file_id = upload_file(service, media_path, description, target_folder_id)
            print(f"Uploaded: {media_path.name} -> Drive ID {file_id}")
            log[media_key] = file_id
            save_log(log_path, log)
            uploaded_count += 1
        except Exception as e:
            print(f"ERROR uploading {media_path.name}: {e}")
            error_count += 1

    print()
    if args.dry_run:
        print(
            f"Dry run complete. Would upload: {len(metadata_files) - skipped_count}, "
            f"Skipped (missing media): {skipped_count}"
        )
        print("Nothing was uploaded. Re-run without --dry-run (after setup) to actually upload.")
    else:
        print(f"Done. Uploaded: {uploaded_count}, Skipped: {skipped_count}, Errors: {error_count}")
        print(f"Progress log saved to {log_path}")


if __name__ == "__main__":
    main()