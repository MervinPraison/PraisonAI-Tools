"""Gmail Tool for PraisonAI Agents.

Send and read emails via Gmail API.

Usage:
    from praisonai_tools import GmailTool
    
    gmail = GmailTool()
    emails = gmail.list_emails()

Environment Variables:
    GMAIL_CREDENTIALS_FILE: Path to credentials.json
    GMAIL_TOKEN_FILE: Path to token.json
    GOOGLE_SERVICE_ACCOUNT_FILE: Service account key for servers (no browser)
    GOOGLE_SERVICE_ACCOUNT_SUBJECT: User the service account acts for (optional)
"""

import os
import re
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._google_auth import build_google_service
from praisonai_tools.tools._actions import given, approval_action
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


def _part_text(part: Dict[str, Any], mime_type: Optional[str]) -> str:
    """Return the first non-blank *mime_type* text in a message part, at any depth."""
    data = part.get("body", {}).get("data")
    if data and part.get("mimeType") == mime_type:
        import base64
        text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")
        if text.strip():
            return text
    for child in part.get("parts", []):
        # Attached files and forwarded messages are not the text of this email.
        if child.get("filename") or child.get("mimeType") == "message/rfc822":
            continue
        text = _part_text(child, mime_type)
        if text:
            return text
    return ""


# One entry of an address list: "name <address>" or an address. The name may hold any "@",
# but an address before a ";" without quotes is one more recipient, so that list is not clear.
_ENTRY = r'(?:(?:"(?:\\.|[^"\\])*"|(?!@[^<>(),;"\s@]* ?;)[^<>(),"])*<| ?)([^<>(),:;"\s@]+@[^<>(),:;"\s@]+)>? ?'


def _reply_recipients(value: str) -> Dict[str, str]:
    """Return each address in an address header with its text for "To", or {} when it is not clear."""
    from email.errors import InvalidHeaderDefect
    from email.policy import default
    from email.utils import formataddr

    header = default.header_factory("To", value)
    names = {a.addr_spec: a.display_name for a in header.addresses}
    if re.fullmatch(f"{_ENTRY}(?:,{_ENTRY})*", value):
        # The address is the part in <>, also when a name without quotes confuses the parser.
        addresses = dict.fromkeys(re.findall(_ENTRY, value), "")
        if list(addresses) != list(names):
            names = addresses
    elif any(isinstance(d, InvalidHeaderDefect) for d in header.defects):
        return {}
    if not all(a.isascii() and a.isprintable() and "=?" not in a for a in names):
        return {}
    recipients = {}
    for address, name in names.items():
        # Nothing folds this text later, so a name that makes the line too long is left out.
        name = " ".join(name.split())
        is_plain = "=?" not in name and name.isprintable()
        text = formataddr((name if is_plain else "", address))
        recipients[address] = text if len(text) - len(address) <= 75 else address
    return recipients


class GmailTool(BaseTool):
    """Tool for Gmail operations."""
    
    name = "gmail"
    description = "Send and read emails via Gmail API."
    approval_actions = {
        "send": "high", "archive": "medium", "label": "medium", "mark_read": "low", "draft": "medium",
        "trash": "high", "reply": "high", "send_email": "high", "archive_email": "medium",
        "label_email": "medium", "draft_email": "medium", "trash_email": "high", "reply_email": "high",
        "list": None, "get": None, "search": None, "list_emails": None, "get_email": None,
        "search_emails": None,
    }
    
    def __init__(
        self,
        credentials_file: Optional[str] = None,
        token_file: Optional[str] = None,
    ):
        self.credentials_file = credentials_file or os.getenv("GMAIL_CREDENTIALS_FILE", "credentials.json")
        self.token_file = token_file or os.getenv("GMAIL_TOKEN_FILE", "token.json")
        # Sign-in files chosen for this tool win over GOOGLE_SERVICE_ACCOUNT_FILE.
        self._use_service_account = not (
            credentials_file or token_file or os.getenv("GMAIL_CREDENTIALS_FILE") or os.getenv("GMAIL_TOKEN_FILE")
        )
        self._service = None
        super().__init__()
    
    @property
    def service(self):
        if self._service is None:
            self._service = build_google_service(
                "gmail", "v1", ["https://www.googleapis.com/auth/gmail.modify"],
                self.credentials_file, self.token_file, self._use_service_account,
            )
        return self._service
    
    def run(
        self,
        action: Literal[
            "list", "get", "send", "search", "archive", "label", "mark_read", "draft", "reply", "trash",
        ] = "list",
        message_id: Optional[str] = None,
        label: Optional[str] = None,
        max_results: Optional[int] = None,
        to: Optional[str] = None,
        subject: Optional[str] = None,
        body: Optional[str] = None,
        query: Optional[str] = None,
        draft: Optional[bool] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one Gmail action.

        Args:
            action: What to do. label adds a label, trash moves to the bin, draft saves without sending,
                reply answers inside the thread.
            message_id: ID of the email (get, archive, label, mark_read, reply, trash)
            label: Label name to add (label), or label ID to list (list, default INBOX)
            max_results: Most emails to return (list, search; default 10)
            to: Recipient address (send, draft)
            subject: Subject line (send, draft)
            body: Plain text of the email (send, draft, reply)
            query: Gmail search, for example from:anna is:unread (search)
            draft: False sends the answer at once instead of saving it as a draft (reply, default True)
        """
        action = action.lower().replace("-", "_")
        
        actions = {
            "list": lambda: self.list_emails(**given(max_results=max_results, label=label), **kwargs),
            "get": lambda: self.get_email(message_id=message_id),
            "send": lambda: self.send_email(**given(to=to, subject=subject, body=body), **kwargs),
            "search": lambda: self.search_emails(query=query, **given(max_results=max_results), **kwargs),
            "archive": lambda: self.archive_email(message_id=message_id),
            "label": lambda: self.label_email(
                message_id=message_id, label=label
            ),
            "mark_read": lambda: self.mark_read(message_id=message_id),
            "draft": lambda: self.draft_email(**given(to=to, subject=subject, body=body), **kwargs),
            "reply": lambda: self.reply_email(message_id=message_id, body=body, **given(draft=draft)),
            "trash": lambda: self.trash_email(message_id=message_id),
        }
        
        handler = actions.get(action)
        if handler:
            return handler()
        return {"error": f"Unknown action: {action}. Available: {', '.join(actions)}"}
    
    def _get_message_headers(self, message_id: str) -> Dict[str, Any]:
        """Get message metadata headers."""
        email_data = self.service.users().messages().get(
            userId="me", id=message_id, format="metadata",
            metadataHeaders=["From", "Subject", "Date"]
        ).execute()
        headers = {h["name"]: h["value"] for h in email_data.get("payload", {}).get("headers", [])}
        return {
            "id": message_id,
            "from": headers.get("From", ""),
            "subject": headers.get("Subject", ""),
            "date": headers.get("Date", ""),
            "snippet": email_data.get("snippet", ""),
        }
    
    def list_emails(self, max_results: int = 10, label: str = "INBOX") -> List[Dict[str, Any]]:
        """List emails."""
        try:
            results = self.service.users().messages().list(
                userId="me", labelIds=[label], maxResults=max_results
            ).execute()
            messages = results.get("messages", [])
            return [self._get_message_headers(msg["id"]) for msg in messages]
        except Exception as e:
            logger.error(f"Gmail list error: {e}")
            return [{"error": str(e)}]
    
    def get_email(self, message_id: str) -> Dict[str, Any]:
        """Get full email by ID."""
        if not message_id:
            return {"error": "message_id is required"}
        
        try:
            email_data = self.service.users().messages().get(
                userId="me", id=message_id, format="full"
            ).execute()
            
            headers = {h["name"]: h["value"] for h in email_data.get("payload", {}).get("headers", [])}
            
            payload = email_data.get("payload", {})
            body = (
                _part_text(payload, "text/plain")
                or _part_text(payload, "text/html")
                or _part_text(payload, payload.get("mimeType"))  # e.g. a bare calendar invite
            )
            
            return {
                "id": message_id,
                "thread_id": email_data.get("threadId", ""),
                "from": headers.get("From", ""),
                "to": headers.get("To", ""),
                "subject": headers.get("Subject", ""),
                "date": headers.get("Date", ""),
                "body": body,
            }
        except Exception as e:
            logger.error(f"Gmail get error: {e}")
            return {"error": str(e)}
    
    def send_email(self, to: str, subject: str, body: str) -> Dict[str, Any]:
        """Send email."""
        if not to or not subject:
            return {"error": "to and subject are required"}
        
        try:
            import base64
            from email.mime.text import MIMEText
            
            message = MIMEText(body)
            message["to"] = to
            message["subject"] = subject
            raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
            
            result = self.service.users().messages().send(
                userId="me", body={"raw": raw}
            ).execute()
            
            return {"success": True, "id": result.get("id")}
        except Exception as e:
            logger.error(f"Gmail send error: {e}")
            return {"error": str(e)}
    
    def search_emails(self, query: Optional[str] = None, max_results: int = 10) -> List[Dict[str, Any]]:
        """Search emails using Gmail query syntax (e.g. from:, subject:, is:unread)."""
        if not query:
            return [{"error": "query is required"}]
        
        try:
            results = self.service.users().messages().list(
                userId="me", q=query, maxResults=max_results
            ).execute()
            messages = results.get("messages", [])
            return [self._get_message_headers(msg["id"]) for msg in messages]
        except Exception as e:
            logger.error(f"Gmail search error: {e}")
            return [{"error": str(e)}]
    
    def archive_email(self, message_id: str) -> Dict[str, Any]:
        """Archive an email (remove from Inbox, keep in All Mail)."""
        if not message_id:
            return {"error": "message_id is required"}
        
        try:
            self.service.users().messages().modify(
                userId="me", id=message_id,
                body={"removeLabelIds": ["INBOX"]}
            ).execute()
            logger.info(f"Gmail archived: {message_id}")
            return {"success": True, "id": message_id, "action": "archived"}
        except Exception as e:
            logger.error(f"Gmail archive error: {e}")
            return {"error": str(e)}
    
    def label_email(self, message_id: str, label: str) -> Dict[str, Any]:
        """Add a label to an email. Creates the label if it doesn't exist."""
        if not message_id or not label:
            return {"error": "message_id and label are required"}
        
        try:
            # Resolve label name to ID (create if missing)
            label_id = self._resolve_label_id(label)
            
            self.service.users().messages().modify(
                userId="me", id=message_id,
                body={"addLabelIds": [label_id]}
            ).execute()
            logger.info(f"Gmail labeled {message_id} with {label}")
            return {"success": True, "id": message_id, "label": label, "label_id": label_id}
        except Exception as e:
            logger.error(f"Gmail label error: {e}")
            return {"error": str(e)}
    
    def _resolve_label_id(self, label_name: str) -> str:
        """Find label ID by name, create if it doesn't exist."""
        # Check system labels first
        system_labels = {
            "INBOX": "INBOX", "SENT": "SENT", "TRASH": "TRASH",
            "SPAM": "SPAM", "DRAFT": "DRAFT", "STARRED": "STARRED",
            "IMPORTANT": "IMPORTANT", "UNREAD": "UNREAD",
        }
        if label_name.upper() in system_labels:
            return system_labels[label_name.upper()]
        
        # Search user labels
        results = self.service.users().labels().list(userId="me").execute()
        for lbl in results.get("labels", []):
            if lbl["name"].lower() == label_name.lower():
                return lbl["id"]
        
        # Create new label
        new_label = self.service.users().labels().create(
            userId="me", body={"name": label_name}
        ).execute()
        return new_label["id"]
    
    def mark_read(self, message_id: str) -> Dict[str, Any]:
        """Mark an email as read (remove UNREAD label)."""
        if not message_id:
            return {"error": "message_id is required"}
        
        try:
            self.service.users().messages().modify(
                userId="me", id=message_id,
                body={"removeLabelIds": ["UNREAD"]}
            ).execute()
            logger.info(f"Gmail marked read: {message_id}")
            return {"success": True, "id": message_id, "action": "marked_read"}
        except Exception as e:
            logger.error(f"Gmail mark_read error: {e}")
            return {"error": str(e)}
    
    def draft_email(self, to: str, subject: str, body: str) -> Dict[str, Any]:
        """Create an email draft (doesn't send it)."""
        if not to or not subject:
            return {"error": "to and subject are required"}
        
        try:
            import base64
            from email.mime.text import MIMEText
            
            message = MIMEText(body or "")
            message["to"] = to
            message["subject"] = subject
            raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
            
            result = self.service.users().drafts().create(
                userId="me", body={"message": {"raw": raw}}
            ).execute()
            
            draft_id = result.get("id", "unknown")
            logger.info(f"Gmail draft created: {draft_id}")
            return {"success": True, "draft_id": draft_id, "action": "draft_created"}
        except Exception as e:
            logger.error(f"Gmail draft error: {e}")
            return {"error": str(e)}
    
    def reply_email(self, message_id: str, body: str, draft: bool = True) -> Dict[str, Any]:
        """Answer an email inside its thread. Creates a draft; sends only with draft=False."""
        if not message_id or not body:
            return {"error": "message_id and body are required"}
        
        try:
            import base64
            from email import message_from_bytes
            from email.message import EmailMessage
            from email.policy import default
            
            original = self.service.users().messages().get(
                userId="me", id=message_id, format="metadata",
                metadataHeaders=["From", "Reply-To", "To", "Subject", "Message-ID", "References"],
            ).execute()
            # Senders write header names differently, and long values are folded over lines.
            headers = {
                h["name"].lower(): " ".join(h["value"].split())
                for h in original.get("payload", {}).get("headers", [])
            }
            thread_id = original["threadId"]
            if "SENT" in original.get("labelIds", []):
                to = headers.get("to", "")
            else:
                to = headers.get("reply-to") or headers.get("from", "")
            # Decode first: an encoded subject can hide its "Re:", or hold a line break.
            subject = " ".join(str(default.header_factory("Subject", headers.get("subject", ""))).split())
            if not subject.lower().startswith("re:"):
                subject = f"Re: {subject}"
            
            recipients = _reply_recipients(to)
            message = EmailMessage()
            message["Subject"] = subject
            message.set_content(body)
            to_lines = ",\n ".join(recipients.values())
            content = f"To: {to_lines}\n".encode("ascii") + message.as_bytes()
            # Read the recipients back from the email itself for the result.
            sent_to = message_from_bytes(content, policy=default)["To"]
            if not recipients or [a.addr_spec for a in sent_to.addresses] != list(recipients):
                logger.warning(f"Gmail reply to {message_id} not written: no usable address")
                return {"error": "The original email has no usable address to reply to. Answer it in Gmail"}
            original_id = headers.get("message-id")
            if original_id:
                # Python before 3.13 would encode a long Message-ID, which breaks the thread,
                # so write the IDs as they are, one per line. They hold no line breaks here.
                references = "\n ".join(f"{headers.get('references', '')} {original_id}".split())
                ids = f"In-Reply-To: {original_id}\nReferences: {references}\n"
                content = ids.encode("ascii", "replace") + content
            request = {"raw": base64.urlsafe_b64encode(content).decode("utf-8"), "threadId": thread_id}
            
            result = {"success": True, "thread_id": thread_id, "to": str(sent_to)}
            # Only an explicit False sends, so an odd value cannot send by accident.
            if draft is False:
                sent = self.service.users().messages().send(userId="me", body=request).execute()
                result["id"] = sent.get("id")
            else:
                created = self.service.users().drafts().create(
                    userId="me", body={"message": request}
                ).execute()
                result["draft_id"] = created.get("id")
            logger.info(f"Gmail reply {'sent' if draft is False else 'drafted'} in thread {thread_id}")
            return result
        except Exception as e:
            logger.error(f"Gmail reply error for {message_id}: {type(e).__name__}")
            return {"error": str(e)}
    
    def trash_email(self, message_id: str) -> Dict[str, Any]:
        """Move an email to trash."""
        if not message_id:
            return {"error": "message_id is required"}
        
        try:
            self.service.users().messages().trash(
                userId="me", id=message_id
            ).execute()
            logger.info(f"Gmail trashed: {message_id}")
            return {"success": True, "id": message_id, "action": "trashed"}
        except Exception as e:
            logger.error(f"Gmail trash error: {e}")
            return {"error": str(e)}


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Convenience functions for direct use
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def list_gmail_emails(max_results: int = 10) -> List[Dict[str, Any]]:
    """List Gmail emails."""
    return GmailTool().list_emails(max_results=max_results)


@approval_action("medium")
def gmail_archive_email(message_id: str) -> Dict[str, Any]:
    """Archive a Gmail email (remove from Inbox).

    Args:
        message_id: Gmail message ID (get from list_gmail_emails)

    Returns:
        Success or error dict
    """
    return GmailTool().archive_email(message_id)


@approval_action("medium")
def gmail_label_email(message_id: str, label: str) -> Dict[str, Any]:
    """Add a label to a Gmail email. Creates the label if needed.

    Args:
        message_id: Gmail message ID
        label: Label name (e.g. "Newsletters", "Important")

    Returns:
        Success or error dict
    """
    return GmailTool().label_email(message_id, label)


@approval_action("low")
def gmail_mark_read(message_id: str) -> Dict[str, Any]:
    """Mark a Gmail email as read.

    Args:
        message_id: Gmail message ID

    Returns:
        Success or error dict
    """
    return GmailTool().mark_read(message_id)


@approval_action("medium")
def gmail_draft_email(to: str, subject: str, body: str) -> Dict[str, Any]:
    """Create a Gmail draft (doesn't send).

    Args:
        to: Recipient email address
        subject: Email subject
        body: Email body text

    Returns:
        Dict with draft_id
    """
    return GmailTool().draft_email(to, subject, body)


@approval_action("high")
def gmail_draft_reply(message_id: str, body: str) -> Dict[str, Any]:
    """Create a Gmail draft that answers an email in its thread (doesn't send).

    Args:
        message_id: Gmail message ID of the email to answer
        body: Reply text

    Returns:
        Dict with draft_id, thread_id and to (everyone the reply goes to), or error
    """
    return GmailTool().reply_email(message_id, body)


@approval_action("high")
def gmail_trash_email(message_id: str) -> Dict[str, Any]:
    """Move a Gmail email to trash.

    Args:
        message_id: Gmail message ID

    Returns:
        Success or error dict
    """
    return GmailTool().trash_email(message_id)
