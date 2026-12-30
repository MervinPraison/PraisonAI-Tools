"""Google Drive Tool for PraisonAI Agents.

Google Drive file operations.

Usage:
    from praisonai_tools import GoogleDriveTool
    
    drive = GoogleDriveTool()
    files = drive.list_files()

Environment Variables:
    GOOGLE_DRIVE_CREDENTIALS_FILE: Path to credentials.json
    GOOGLE_SERVICE_ACCOUNT_FILE: Service account key for servers (no browser)
    GOOGLE_SERVICE_ACCOUNT_SUBJECT: User the service account acts for (optional)
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._google_auth import build_google_service
from praisonai_tools.tools._actions import given
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


class GoogleDriveTool(BaseTool):
    """Tool for Google Drive operations."""
    
    name = "google_drive"
    description = "Google Drive file operations."
    approval_actions = {
        "download": "medium",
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
                "drive", "v3", ["https://www.googleapis.com/auth/drive"],
                self.credentials_file, "drive_token.json", self._use_service_account,
            )
        return self._service
    
    def run(
        self,
        action: Literal["list", "get", "search", "download"] = "list",
        file_id: Optional[str] = None,
        query: Optional[str] = None,
        output_path: Optional[str] = None,
        page_size: Optional[int] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one Google Drive action.

        Args:
            action: What to do.
            file_id: ID of the file (get, download)
            query: Part of the file name (search)
            output_path: Local path to save the file to (download)
            page_size: Most files to return (list, default 20)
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
        else:
            return {"error": f"Unknown action: {action}"}
    
    def list_files(self, page_size: int = 20) -> List[Dict[str, Any]]:
        """List files."""
        try:
            results = self.service.files().list(
                pageSize=page_size,
                fields="files(id, name, mimeType, modifiedTime)"
            ).execute()
            return results.get("files", [])
        except Exception as e:
            logger.error(f"Google Drive list error: {e}")
            return [{"error": str(e)}]
    
    def get_file(self, file_id: str) -> Dict[str, Any]:
        """Get file metadata."""
        if not file_id:
            return {"error": "file_id is required"}
        try:
            return self.service.files().get(fileId=file_id).execute()
        except Exception as e:
            logger.error(f"Google Drive get error: {e}")
            return {"error": str(e)}
    
    def search(self, query: str) -> List[Dict[str, Any]]:
        """Search files."""
        if not query:
            return [{"error": "query is required"}]
        try:
            results = self.service.files().list(
                q=f"name contains '{query}'",
                fields="files(id, name, mimeType)"
            ).execute()
            return results.get("files", [])
        except Exception as e:
            logger.error(f"Google Drive search error: {e}")
            return [{"error": str(e)}]
    
    def download(self, file_id: str, output_path: str) -> Dict[str, Any]:
        """Download file."""
        if not file_id or not output_path:
            return {"error": "file_id and output_path are required"}
        try:
            from googleapiclient.http import MediaIoBaseDownload
            import io
            
            request = self.service.files().get_media(fileId=file_id)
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
            return {"error": str(e)}


def list_drive_files(page_size: int = 20) -> List[Dict[str, Any]]:
    """List Google Drive files."""
    return GoogleDriveTool().list_files(page_size=page_size)
