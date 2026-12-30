"""Google Docs Tool for PraisonAI Agents.

Read, create and add to Google Docs.

Usage:
    from praisonai_tools import GoogleDocsTool

    docs = GoogleDocsTool()
    text = docs.read_document("https://docs.google.com/document/d/.../edit")
    docs.create_document("Weekly summary", "Everything shipped.")

Environment Variables:
    GOOGLE_DOCS_CREDENTIALS: Path to credentials.json
    GOOGLE_DOCS_TOKEN: Path to the saved sign-in (default docs_token.json)
    GOOGLE_SERVICE_ACCOUNT_FILE: Service account key for servers (no browser)
    GOOGLE_SERVICE_ACCOUNT_SUBJECT: User the service account acts for (optional)
"""

import logging
import os
import re
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._google_auth import build_google_service
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


def _content_text(content: List[Dict[str, Any]]) -> str:
    """Return the text of Docs body content; headings get markdown marks."""
    out = []
    for item in content or []:
        if "paragraph" in item:
            paragraph = item["paragraph"]
            text = "".join(
                e.get("textRun", {}).get("content", "") for e in paragraph.get("elements", [])
            )
            style = paragraph.get("paragraphStyle", {}).get("namedStyleType", "")
            if style.startswith("HEADING_") and text.strip():
                text = "#" * int(style[-1]) + " " + text
            out.append(text)
        elif "table" in item:
            for row in item["table"].get("tableRows", []):
                cells = [_content_text(c.get("content")).strip() for c in row.get("tableCells", [])]
                out.append(" | ".join(cells) + "\n")
    return "".join(out)


def _tabs_text(tabs: List[Dict[str, Any]]) -> str:
    """Return the text of every tab, including tabs inside tabs."""
    return "".join(
        _content_text(tab.get("documentTab", {}).get("body", {}).get("content"))
        + _tabs_text(tab.get("childTabs", []))
        for tab in tabs
    )


class GoogleDocsTool(BaseTool):
    """Tool for Google Docs operations."""

    name = "google_docs"
    description = "Read, create and add text to Google Docs."
    approval_actions = {"create_document": "medium", "append_text": "medium", "read_document": None}

    def __init__(self, credentials_file: Optional[str] = None, token_file: Optional[str] = None):
        self.credentials_file = credentials_file or os.getenv("GOOGLE_DOCS_CREDENTIALS", "credentials.json")
        self.token_file = token_file or os.getenv("GOOGLE_DOCS_TOKEN", "docs_token.json")
        # Sign-in files chosen for this tool win over GOOGLE_SERVICE_ACCOUNT_FILE.
        self._use_service_account = not (
            credentials_file or token_file or os.getenv("GOOGLE_DOCS_CREDENTIALS") or os.getenv("GOOGLE_DOCS_TOKEN")
        )
        self._service = None
        super().__init__()

    @property
    def service(self):
        if self._service is None:
            self._service = build_google_service(
                "docs", "v1", ["https://www.googleapis.com/auth/documents"],
                self.credentials_file, self.token_file, self._use_service_account,
            )
        return self._service

    def run(
        self,
        action: Literal["read_document", "create_document", "append_text"] = "read_document",
        document_id: Optional[str] = None,
        title: Optional[str] = None,
        text: str = "",
    ) -> Union[str, Dict[str, Any]]:
        """Read, create or add to a Google document.

        Args:
            action: What to do.
            document_id: ID or link of the document (read_document, append_text)
            title: Title of the new document (create_document)
            text: Text of the new document (create_document), or the text to add at the end (append_text)
        """
        action = action.lower().replace("-", "_")
        if action == "read_document":
            return self.read_document(document_id)
        if action == "create_document":
            return self.create_document(title, text)
        if action == "append_text":
            return self.append_text(document_id, text)
        return {"error": f"Unknown action: {action}"}

    def read_document(self, document_id: str) -> Union[str, Dict[str, Any]]:
        """Return a document's text, all tabs included. Takes an ID or a link."""
        if not document_id:
            return {"error": "document_id is required"}
        try:
            doc = self.service.documents().get(
                documentId=self._id(document_id), includeTabsContent=True
            ).execute()
            return _tabs_text(doc.get("tabs", []))
        except Exception as e:
            logger.error(f"Google Docs read error: {e}")
            return {"error": str(e)}

    def create_document(self, title: str, text: str = "") -> Dict[str, Any]:
        """Create a document and return its ID and link.

        With a service account, set GOOGLE_SERVICE_ACCOUNT_SUBJECT: a service
        account alone cannot own Drive files, so it can only read and add to
        documents shared with it.
        """
        if not title:
            return {"error": "title is required"}
        try:
            doc = self.service.documents().create(body={"title": title}).execute()
        except Exception as e:
            logger.error(f"Google Docs create error: {e}")
            error = str(e)
            if (self._use_service_account and os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE")
                    and not os.getenv("GOOGLE_SERVICE_ACCOUNT_SUBJECT")):
                error += (
                    ". A service account cannot own Drive files. Set GOOGLE_SERVICE_ACCOUNT_SUBJECT to the "
                    "user it acts for, or share an existing document with it and use append_text."
                )
            return {"error": error}
        created = {
            "document_id": doc["documentId"],
            "url": f"https://docs.google.com/document/d/{doc['documentId']}/edit",
        }
        # The document exists now, so a failure to fill it still reports its ID.
        return {**created, **(self.append_text(doc["documentId"], text) if text else {"success": True})}

    def append_text(self, document_id: str, text: str) -> Dict[str, Any]:
        """Add text to the end of a document."""
        if not document_id or not text:
            return {"error": "document_id and text are required"}
        try:
            insert = {"insertText": {"endOfSegmentLocation": {}, "text": text}}
            self.service.documents().batchUpdate(
                documentId=self._id(document_id), body={"requests": [insert]}
            ).execute()
            return {"success": True}
        except Exception as e:
            logger.error(f"Google Docs append error: {e}")
            return {"error": str(e)}

    @staticmethod
    def _id(document_id: str) -> str:
        match = re.search(r"/document/(?:u/\d+/)?d/([\w-]+)", document_id)
        return match.group(1) if match else document_id


def read_google_doc(document_id: str) -> Union[str, Dict[str, Any]]:
    """Read the text of a Google Doc.

    Args:
        document_id: The document's ID or its docs.google.com link

    Returns:
        The document's text, or an error dict
    """
    return GoogleDocsTool().read_document(document_id)


def create_google_doc(title: str, text: str = "") -> Dict[str, Any]:
    """Create a Google Doc.

    Args:
        title: Title of the new document
        text: Plain text to put in it

    Returns:
        Dict with document_id and url, or an error dict
    """
    return GoogleDocsTool().create_document(title, text)
