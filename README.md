# Google Drive Metadata Media Uploader

A Python CLI utility that uploads media files (`.jpg`, `.png`, `.webp`, `.heic`,
`.mp4`, `.mov`, `.gif`, etc.) to Google Drive while automatically populating each file's Drive **description** field from its Google Takeout-style
`*.supplemental-metadata.json` sidecar file.

---

## Features

- **Automatic Metadata Normalization:** Parses `description` values from `<filename>.<ext>.supplemental-metadata.json`, splitting on `|` and `•`, preserving URLs verbatim, and converting descriptive phrases to `snake_case` tokens for clean searchability in Google Drive.
- **Resumable Uploads & Crash Recovery:** Uses `MediaFileUpload(..., resumable=True)` and persists an incremental `upload_log_<account>.json` after every file so interrupted runs resume cleanly without re-uploading completed files.
- **Directory Mirroring (`--recursive --mirror-structure`):** Recreates your local nested folder hierarchy on Google Drive automatically, using an in-run folder cache to minimize API calls.
- **Multi-Account Support (`--account`):** Stores separate OAuth tokens (`token_<label>.json`) per account label so switching between accounts never invalidates another session.
- **Zero-Credential Dry Run (`--dry-run`):** Preview exactly which files, normalized descriptions, and destination folders will be processed before authenticating or uploading.

---

## Setup

### 1. Google Cloud OAuth Setup
1. Create a project in the [Google Cloud Console](https://console.cloud.google.com/) and enable the **Google Drive API**.
2. Configure the OAuth consent screen and create an **OAuth Client ID** (Application type: **Desktop app**).
3. Download the JSON file, rename it to `credentials.json`, and place it in the project root.

### 2. Install Dependencies
```bash
pip install -r requirements.txt
```

## Usage

```bash
# Preview only (no credentials required):
python drive_upload_with_description.py /path/to/media --dry-run

# Upload directly to Drive root ("My Drive"):
python drive_upload_with_description.py /path/to/media

# Upload into a specific Drive folder:
python drive_upload_with_description.py /path/to/media --drive-folder-id YOUR_FOLDER_ID

# Recursively scan subfolders and mirror the local folder tree on Drive:
python drive_upload_with_description.py /path/to/media --recursive --mirror-structure

# Use a named Google account session (saves to token_work.json):
python drive_upload_with_description.py /path/to/media --account work
```