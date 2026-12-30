"""Google Drive Tool for PraisonAI Agents.

Google Drive file operations.

Usage:
    from praisonai_tools import GoogleDriveTool
    
    drive = GoogleDriveTool()
    files = drive.list_files()
    drive.upload("report.pdf", folder_id="https://drive.google.com/drive/folders/...")

Environment Variables:
    GOOGLE_DRIVE_CREDENTIALS_FILE: Path to credentials.json
    GOOGLE_SERVICE_ACCOUNT_FILE: Service account key for servers (no browser)
    GOOGLE_SERVICE_ACCOUNT_SUBJECT: User the service account acts for (optional)
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._google_auth import build_google_service, drive_folder_id, google_error
from praisonai_tools.tools._actions import given
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)

_SCOPE = "https://www.googleapis.com/auth/drive"


class GoogleDriveTool(BaseTool):
    """Tool for Google Drive operations."""
    
    name = "google_drive"
    description = "Google Drive file operations: list, search, download and upload files."
    approval_actions = {
        "download": "medium", "upload": "medium",
        "list": None, "get": None, "search": None, "list_files": None, "get_file": None,
    }
    
    def __init__(self, credentials_file: Optional[str] = None):
        self.credentials_file = credentials_file or os.getenv("GOOGLE_DRIVE_CREDENTIALS_FILE", "credentials.json")
        # Sign-in files chosen for this tool win over GOOGLE_SERVICE_ACCOUNT_FILE.
        self._use_service_account = not (
            credentials_file or os.getenv("GOOGLE_DRIVE_CREDENTIALS_FILE")
        )
        self._service = None
        super().__init__()
    
    @property
    def service(self):
        if self._service is None:
            self._service = build_google_service(
                "drive", "v3", [_SCOPE],
                self.credentials_file, "drive_token.json", self._use_service_account,
            )
        return self._service
    
    def run(
        self,
        action: Literal["list", "get", "search", "download", "upload"] = "list",
        file_id: Optional[str] = None,
        query: Optional[str] = None,
        output_path: Optional[str] = None,
        page_size: Optional[int] = None,
        file_path: Optional[str] = None,
        name: Optional[str] = None,
        folder_id: Optional[str] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one Google Drive action.

        Args:
            action: What to do.
            file_id: ID of the file (get, download)
            query: Part of the file name (search)
            output_path: Local path to save the file to (download)
            page_size: Most files to return (list, default 20)
            file_path: Local path of the file to send (upload)
            name: Name of the file in Drive (upload, default its local name)
            folder_id: ID or link of the folder that gets the file (upload, default My Drive)
        """
        action = action.lower().replace("-", "_")
        
        if action == "list":
            return self.list_files(**given(page_size=page_size), **kwargs)
        elif action == "get":
            return self.get_file(file_id=file_id)
        elif action == "search":
            return self.search(query=query)
        elif action == "download":
            return self.download(file_id=file_id, output_path=output_path)
        elif action == "upload":
            return self.upload(file_path=file_path, name=name, folder_id=folder_id)
        else:
            return {"error": f"Unknown action: {action}"}
    
    def _find(self, fields: str, **params: Any) -> List[Dict[str, Any]]:
        """Return files of My Drive and of every shared drive the account is a member of."""
        # Without corpora, Drive leaves out shared drive files the account has not opened yet.
        results = self.service.files().list(
            corpora="allDrives", supportsAllDrives=True, includeItemsFromAllDrives=True,
            fields=f"incompleteSearch, files({fields})", **params,
        ).execute()
        if results.get("incompleteSearch"):
            logger.warning("Google Drive did not search every shared drive, so files may be missing")
        return results.get("files", [])
    
    def list_files(self, page_size: int = 20) -> List[Dict[str, Any]]:
        """List files."""
        try:
            return self._find("id, name, mimeType, modifiedTime", pageSize=page_size)
        except Exception as e:
            logger.error(f"Google Drive list error: {e}")
            return [{"error": google_error(e, _SCOPE)}]
    
    def get_file(self, file_id: str) -> Dict[str, Any]:
        """Get file metadata."""
        if not file_id:
            return {"error": "file_id is required"}
        try:
            return self.service.files().get(fileId=file_id, supportsAllDrives=True).execute()
        except Exception as e:
            logger.error(f"Google Drive get error: {e}")
            return {"error": google_error(e, _SCOPE)}
    
    def search(self, query: str) -> List[Dict[str, Any]]:
        """Search files."""
        if not query:
            return [{"error": "query is required"}]
        # Drive ends the text at the first ' that has no backslash before it.
        quoted = query.replace("\\", "\\\\").replace("'", "\\'")
        try:
            return self._find("id, name, mimeType", q=f"name contains '{quoted}'")
        except Exception as e:
            logger.error(f"Google Drive search error: {e}")
            return [{"error": google_error(e, _SCOPE)}]
    
    def download(self, file_id: str, output_path: str) -> Dict[str, Any]:
        """Download file."""
        if not file_id or not output_path:
            return {"error": "file_id and output_path are required"}
        try:
            from googleapiclient.http import MediaIoBaseDownload
            import io
            
            request = self.service.files().get_media(fileId=file_id, supportsAllDrives=True)
            fh = io.BytesIO()
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            
            with open(output_path, "wb") as f:
                f.write(fh.getvalue())
            return {"success": True, "output_path": output_path}
        except Exception as e:
            logger.error(f"Google Drive download error: {e}")
            return {"error": google_error(e, _SCOPE)}
    
    def upload(
        self, file_path: str, name: Optional[str] = None, folder_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Upload a local file as a new file and return its ID and link.

        A service account has no storage of its own. Give it a folder in a
        shared drive, or set GOOGLE_SERVICE_ACCOUNT_SUBJECT.
        """
        if not file_path:
            return {"error": "file_path is required"}
        if not os.path.isfile(file_path):
            return {"error": f"File not found: {file_path}"}
        try:
            service = self.service
            from googleapiclient.http import MediaFileUpload
            
            body: Dict[str, Any] = {"name": name or os.path.basename(file_path)}
            if folder_id:
                body["parents"] = [drive_folder_id(folder_id)]
            # An empty file cannot be sent in parts.
            media = MediaFileUpload(file_path, resumable=os.path.getsize(file_path) > 0)
            created = service.files().create(
                body=body, media_body=media, fields="id, name, webViewLink", supportsAllDrives=True,
            ).execute()
            return {
                "success": True, "id": created["id"], "name": created.get("name"),
                "url": created.get("webViewLink"),
            }
        except Exception as e:
            logger.error(f"Google Drive upload error: {e}")
            return {"error": google_error(e, _SCOPE)}


def list_drive_files(page_size: int = 20) -> List[Dict[str, Any]]:
    """List Google Drive files."""
    return GoogleDriveTool().list_files(page_size=page_size)


def upload_drive_file(
    file_path: str, name: Optional[str] = None, folder_id: Optional[str] = None
) -> Dict[str, Any]:
    """Upload a local file to Google Drive.

    Args:
        file_path: Path of the local file
        name: Name of the file in Drive (default its local name)
        folder_id: ID or link of the folder that gets it (default My Drive)

    Returns:
        Dict with id, name and url, or an error dict
    """
    return GoogleDriveTool().upload(file_path, name=name, folder_id=folder_id)
