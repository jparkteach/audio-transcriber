import os
import pickle

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
TOKEN_PATH = "token.pickle"
CREDS_PATH = "credentials.json"


def get_drive_service(interactive=True):
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    creds = None

    if os.path.exists(TOKEN_PATH):
        with open(TOKEN_PATH, "rb") as f:
            creds = pickle.load(f)

    if creds and creds.valid:
        return build("drive", "v3", credentials=creds)

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(TOKEN_PATH, "wb") as f:
            pickle.dump(creds, f)
        return build("drive", "v3", credentials=creds)

    if not interactive:
        return None

    if not os.path.exists(CREDS_PATH):
        raise FileNotFoundError(
            "credentials.json not found. Download it from Google Cloud Console "
            "and place it in the transcriber/ directory."
        )

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(CREDS_PATH, SCOPES)
    creds = flow.run_local_server(port=0)

    with open(TOKEN_PATH, "wb") as f:
        pickle.dump(creds, f)

    from googleapiclient.discovery import build

    return build("drive", "v3", credentials=creds)


def upload_to_drive(file_path, filename, folder_id=None):
    from googleapiclient.http import MediaFileUpload

    service = get_drive_service(interactive=True)
    if not service:
        raise RuntimeError("Could not authenticate with Google Drive.")

    mime = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    metadata = {"name": filename}
    if folder_id:
        metadata["parents"] = [folder_id]

    media = MediaFileUpload(file_path, mimetype=mime, resumable=True)
    result = (
        service.files()
        .create(body=metadata, media_body=media, fields="id,webViewLink")
        .execute()
    )
    return result.get("id"), result.get("webViewLink", "")
