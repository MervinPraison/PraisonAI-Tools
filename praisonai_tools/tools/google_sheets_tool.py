"""Google Sheets Tool for PraisonAI Agents.

Read and write Google Sheets.

Usage:
    from praisonai_tools import GoogleSheetsTool
    
    sheets = GoogleSheetsTool()
    data = sheets.read(spreadsheet_id="...", range_name="Sheet1!A1:D10")

Environment Variables:
    GOOGLE_SHEETS_CREDENTIALS: Path to credentials.json
    GOOGLE_SERVICE_ACCOUNT_FILE: Service account key for servers (no browser)
    GOOGLE_SERVICE_ACCOUNT_SUBJECT: User the service account acts for (optional)
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._google_auth import build_google_service
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


class GoogleSheetsTool(BaseTool):
    """Tool for Google Sheets operations."""
    
    name = "google_sheets"
    description = "Read and write Google Sheets data."
    approval_actions = {"write": "medium", "append": "medium", "read": None}
    
    def __init__(
        self,
        credentials_path: Optional[str] = None,
        token_path: Optional[str] = None,
    ):
        self.credentials_path = credentials_path or os.getenv("GOOGLE_SHEETS_CREDENTIALS", "credentials.json")
        self.token_path = token_path or os.getenv("GOOGLE_SHEETS_TOKEN", "sheets_token.json")
        # Sign-in files chosen for this tool win over GOOGLE_SERVICE_ACCOUNT_FILE.
        self._use_service_account = not (
            credentials_path or token_path or os.getenv("GOOGLE_SHEETS_CREDENTIALS") or os.getenv("GOOGLE_SHEETS_TOKEN")
        )
        self._service = None
        super().__init__()
    
    @property
    def service(self):
        if self._service is None:
            self._service = build_google_service(
                "sheets", "v4", ["https://www.googleapis.com/auth/spreadsheets"],
                self.credentials_path, self.token_path, self._use_service_account,
            )
        return self._service
    
    def run(
        self,
        action: Literal["read", "write", "append"] = "read",
        spreadsheet_id: Optional[str] = None,
        range_name: Optional[str] = None,
        values: Optional[List[List]] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[List]]:
        """Run one Google Sheets action.

        Args:
            action: What to do. write replaces the cells of the range, append adds rows after it.
            spreadsheet_id: Spreadsheet ID from its URL
            range_name: Range in A1 notation, for example Sheet1!A1:C10
            values: Rows of cell values (write, append)
        """
        action = action.lower().replace("-", "_")
        
        if action == "read":
            return self.read(spreadsheet_id=spreadsheet_id, range_name=range_name)
        elif action == "write":
            return self.write(spreadsheet_id=spreadsheet_id, range_name=range_name, values=values)
        elif action == "append":
            return self.append(spreadsheet_id=spreadsheet_id, range_name=range_name, values=values)
        else:
            return {"error": f"Unknown action: {action}"}
    
    def read(self, spreadsheet_id: str, range_name: str) -> List[List]:
        """Read data from sheet."""
        if not spreadsheet_id or not range_name:
            return [["error: spreadsheet_id and range_name required"]]
        
        try:
            result = self.service.spreadsheets().values().get(
                spreadsheetId=spreadsheet_id,
                range=range_name,
            ).execute()
            return result.get("values", [])
        except Exception as e:
            logger.error(f"Google Sheets read error: {e}")
            return [[f"error: {e}"]]
    
    def write(self, spreadsheet_id: str, range_name: str, values: List[List]) -> Dict[str, Any]:
        """Write data to sheet."""
        if not spreadsheet_id or not range_name:
            return {"error": "spreadsheet_id and range_name required"}
        if not values:
            return {"error": "values required"}
        
        try:
            body = {"values": values}
            result = self.service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=range_name,
                valueInputOption="USER_ENTERED",
                body=body,
            ).execute()
            return {
                "success": True,
                "updated_cells": result.get("updatedCells"),
                "updated_range": result.get("updatedRange"),
            }
        except Exception as e:
            logger.error(f"Google Sheets write error: {e}")
            return {"error": str(e)}
    
    def append(self, spreadsheet_id: str, range_name: str, values: List[List]) -> Dict[str, Any]:
        """Append data to sheet."""
        if not spreadsheet_id or not range_name:
            return {"error": "spreadsheet_id and range_name required"}
        if not values:
            return {"error": "values required"}
        
        try:
            body = {"values": values}
            result = self.service.spreadsheets().values().append(
                spreadsheetId=spreadsheet_id,
                range=range_name,
                valueInputOption="USER_ENTERED",
                body=body,
            ).execute()
            return {
                "success": True,
                "updated_cells": result.get("updates", {}).get("updatedCells"),
            }
        except Exception as e:
            logger.error(f"Google Sheets append error: {e}")
            return {"error": str(e)}


def read_google_sheet(spreadsheet_id: str, range_name: str) -> List[List]:
    """Read Google Sheet."""
    return GoogleSheetsTool().read(spreadsheet_id=spreadsheet_id, range_name=range_name)
