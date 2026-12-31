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
    GOOGLE_DOCS_FOLDER_ID: Drive folder that gets new documents (optional)
    GOOGLE_SERVICE_ACCOUNT_FILE: Service account key for servers (no browser)
    GOOGLE_SERVICE_ACCOUNT_SUBJECT: User the service account acts for (optional)
"""

import logging
import os
import re
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._google_auth import build_google_service, drive_folder_id, google_error
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)


_SCOPE = "https://www.googleapis.com/auth/documents"
_DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"


def _link(text: Optional[str], url: str) -> str:
    return f"[{text}]({url})" if text and text != url else url


def _picture(objects: Dict[str, Any], object_id: Optional[str], properties: str) -> str:
    """Return a marker for a picture, with its title or description."""
    embedded = objects.get(object_id, {}).get(properties, {}).get("embeddedObject", {})
    label = embedded.get("title") or embedded.get("description")
    return f"[image: {label}]" if label else "[image]"


def _element_text(element: Dict[str, Any], pictures: Dict[str, Any]) -> str:
    """Return the text of one part of a paragraph: text, a chip or a picture."""
    if "person" in element:
        person = element["person"].get("personProperties", {})
        email = person.get("email", "")
        return f"{person['name']} <{email}>" if person.get("name") and person["name"] != email else email
    if "richLink" in element:
        link = element["richLink"].get("richLinkProperties", {})
        return _link(link.get("title"), link.get("uri", ""))
    if "dateElement" in element:
        return element["dateElement"].get("dateElementProperties", {}).get("displayText", "")
    if "inlineObjectElement" in element:
        object_id = element["inlineObjectElement"].get("inlineObjectId")
        return _picture(pictures, object_id, "inlineObjectProperties")
    return element.get("textRun", {}).get("content", "")


def _content_text(content: List[Dict[str, Any]], tab: Optional[Dict[str, Any]] = None) -> str:
    """Return the text of Docs body content; headings get markdown marks."""
    tab = tab or {}
    pictures = tab.get("inlineObjects", {})
    out = []
    for item in content or []:
        if "paragraph" in item:
            paragraph = item["paragraph"]
            text = "".join(_element_text(e, pictures) for e in paragraph.get("elements", []))
            style = paragraph.get("paragraphStyle", {}).get("namedStyleType", "")
            if style.startswith("HEADING_") and text.strip():
                text = "#" * int(style[-1]) + " " + text
            for object_id in paragraph.get("positionedObjectIds", []):
                out.append(_picture(tab.get("positionedObjects", {}), object_id, "positionedObjectProperties") + "\n")
            out.append(text)
        elif "table" in item:
            for row in item["table"].get("tableRows", []):
                cells = [_content_text(c.get("content"), tab).strip() for c in row.get("tableCells", [])]
                out.append(" | ".join(cells) + "\n")
    return "".join(out)


def _tabs_text(tabs: List[Dict[str, Any]]) -> str:
    """Return the text of every tab, including tabs inside tabs."""
    return "".join(
        _content_text(tab.get("documentTab", {}).get("body", {}).get("content"), tab.get("documentTab"))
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
        self._drive = None
        super().__init__()

    @property
    def service(self):
        if self._service is None:
            self._service = build_google_service(
                "docs", "v1", [_SCOPE],
                self.credentials_file, self.token_file, self._use_service_account,
            )
        return self._service

    @property
    def drive(self):
        """Drive client, only for new documents in a folder: the Docs API cannot choose one."""
        if self._drive is None:
            self._drive = build_google_service(
                "drive", "v3", [_DRIVE_SCOPE],
                self.credentials_file, self.token_file, self._use_service_account,
            )
        return self._drive

    def run(
        self,
        action: Literal["read_document", "create_document", "append_text"] = "read_document",
        document_id: Optional[str] = None,
        title: Optional[str] = None,
        text: str = "",
        folder_id: Optional[str] = None,
    ) -> Union[str, Dict[str, Any]]:
        """Read, create or add to a Google document.

        Args:
            action: What to do.
            document_id: ID or link of the document (read_document, append_text)
            title: Title of the new document (create_document)
            text: Text of the new document (create_document), or the text to add at the end (append_text)
            folder_id: ID or link of the Drive folder that gets the new document (create_document,
                default My Drive)
        """
        action = action.lower().replace("-", "_")
        if action == "read_document":
            return self.read_document(document_id)
        if action == "create_document":
            return self.create_document(title, text, folder_id)
        if action == "append_text":
            return self.append_text(document_id, text)
        return {"error": f"Unknown action: {action}"}

    def read_document(self, document_id: str) -> Union[str, Dict[str, Any]]:
        """Return a document's text, all tabs included. Takes an ID or a link.

        People, dates and file links come as their text, pictures as "[image]".
        """
        if not document_id:
            return {"error": "document_id is required"}
        try:
            doc = self.service.documents().get(
                documentId=self._id(document_id), includeTabsContent=True
            ).execute()
            return _tabs_text(doc.get("tabs", []))
        except Exception as e:
            logger.error(f"Google Docs read error: {e}")
            return {"error": google_error(e, _SCOPE)}

    def create_document(self, title: str, text: str = "", folder_id: Optional[str] = None) -> Dict[str, Any]:
        """Create a document and return its ID and link.

        It goes into *folder_id* (an ID or a link), else into the folder named
        by GOOGLE_DOCS_FOLDER_ID, else into My Drive. A folder needs access to
        Drive as well, so the first time there is one more sign-in.

        A service account alone cannot own Drive files. Give it a folder in a
        shared drive (a folder of a personal My Drive does not help), or set
        GOOGLE_SERVICE_ACCOUNT_SUBJECT. Without these it can only read and add
        to documents shared with it.
        """
        if not title:
            return {"error": "title is required"}
        folder = folder_id or os.getenv("GOOGLE_DOCS_FOLDER_ID")
        try:
            if folder:
                document_id = self.drive.files().create(
                    body={
                        "name": title,
                        "mimeType": "application/vnd.google-apps.document",
                        "parents": [drive_folder_id(folder)],
                    },
                    fields="id", supportsAllDrives=True,
                ).execute()["id"]
            else:
                document_id = self.service.documents().create(body={"title": title}).execute()["documentId"]
        except Exception as e:
            logger.error(f"Google Docs create error: {e}")
            error = google_error(e, _DRIVE_SCOPE if folder else _SCOPE)
            if (not folder and self._use_service_account and os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE")
                    and not os.getenv("GOOGLE_SERVICE_ACCOUNT_SUBJECT")):
                error += (
                    ". A service account cannot own Drive files. Pass folder_id with a folder in a shared "
                    "drive, set GOOGLE_SERVICE_ACCOUNT_SUBJECT to the user it acts for, or share an existing "
                    "document with it and use append_text."
                )
            return {"error": error}
        created = {
            "document_id": document_id,
            "url": f"https://docs.google.com/document/d/{document_id}/edit",
        }
        # The document exists now, so a failure to fill it still reports its ID.
        return {**created, **(self.append_text(document_id, text) if text else {"success": True})}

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
            return {"error": google_error(e, _SCOPE)}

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


@approval_action("medium")
def create_google_doc(title: str, text: str = "", folder_id: Optional[str] = None) -> Dict[str, Any]:
    """Create a Google Doc.

    Args:
        title: Title of the new document
        text: Plain text to put in it
        folder_id: ID or link of the Drive folder that gets it (default My Drive)

    Returns:
        Dict with document_id and url, or an error dict
    """
    return GoogleDocsTool().create_document(title, text, folder_id)
