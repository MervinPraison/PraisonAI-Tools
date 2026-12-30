"""Unit tests for GoogleDocsTool (fake Docs service, no network)."""

from unittest.mock import MagicMock

import pytest

import praisonai_tools
from praisonai_tools.tools.google_docs_tool import GoogleDocsTool


def _paragraph(text, style="NORMAL_TEXT"):
    # Docs splits a paragraph into runs wherever the formatting changes.
    runs = [{"textRun": {"content": part}} for part in (text[:3], text[3:])]
    return {"paragraph": {"elements": runs, "paragraphStyle": {"namedStyleType": style}}}


def _tab(content, children=()):
    return {"documentTab": {"body": {"content": content}}, "childTabs": list(children)}


@pytest.fixture
def docs(monkeypatch):
    monkeypatch.delenv("GOOGLE_DOCS_FOLDER_ID", raising=False)
    tool = GoogleDocsTool()
    tool._service = MagicMock()
    return tool, tool._service.documents.return_value


def test_read_returns_headings_tables_and_every_tab(docs):
    tool, api = docs
    cell = {"content": [_paragraph("cell\n")]}
    api.get.return_value.execute.return_value = {"tabs": [
        _tab(
            [{"sectionBreak": {}}, _paragraph("Plan\n", "HEADING_2"), _paragraph("Ship it.\n"),
             {"table": {"tableRows": [{"tableCells": [cell, cell]}]}}],
            children=[_tab([_paragraph("Inner tab\n")])],
        ),
    ]}
    text = tool.read_document("https://docs.google.com/document/d/abc-1_2/edit?tab=t.0")
    assert text == "## Plan\nShip it.\ncell | cell\nInner tab\n"
    api.get.assert_called_once_with(documentId="abc-1_2", includeTabsContent=True)


def test_create_puts_the_text_in_the_new_document(docs):
    tool, api = docs
    api.create.return_value.execute.return_value = {"documentId": "new1"}
    result = tool.run(action="create_document", title="Summary", text="Hello")
    assert result == {
        "document_id": "new1", "url": "https://docs.google.com/document/d/new1/edit", "success": True,
    }
    api.batchUpdate.assert_called_once_with(documentId="new1", body={
        "requests": [{"insertText": {"endOfSegmentLocation": {}, "text": "Hello"}}]})


def test_create_in_a_folder(docs, monkeypatch):
    tool, api = docs
    tool._drive = MagicMock()
    files = tool._drive.files.return_value
    files.create.return_value.execute.return_value = {"id": "new1"}
    result = tool.run(action="create_document", title="Summary", text="Hello",
                      folder_id="https://drive.google.com/drive/folders/dir1")
    assert (result["document_id"], result["success"]) == ("new1", True)
    files.create.assert_called_once_with(
        body={"name": "Summary", "mimeType": "application/vnd.google-apps.document", "parents": ["dir1"]},
        fields="id", supportsAllDrives=True,
    )
    api.create.assert_not_called()
    assert api.batchUpdate.call_args.kwargs["documentId"] == "new1"

    monkeypatch.setenv("GOOGLE_DOCS_FOLDER_ID", "dir2")
    tool.create_document("Other")
    assert files.create.call_args.kwargs["body"]["parents"] == ["dir2"]


def test_create_in_a_folder_names_the_missing_scope(docs):
    tool, _ = docs
    tool._drive = MagicMock()
    tool._drive.files.return_value.create.return_value.execute.side_effect = RuntimeError(
        "Request had insufficient authentication scopes.")
    assert "https://www.googleapis.com/auth/drive." in tool.create_document("Summary", folder_id="dir1")["error"]


def test_read_shows_chips_and_pictures(docs):
    tool, api = docs
    elements = [
        {"textRun": {"content": "Owner "}},
        {"person": {"personProperties": {"name": "Ann", "email": "ann@example.com"}}},
        {"textRun": {"content": ", "}},
        {"person": {"personProperties": {"email": "bob@example.com"}}},
        {"textRun": {"content": " by "}},
        {"dateElement": {"dateElementProperties": {"displayText": "Jan 5, 2027"}}},
        {"textRun": {"content": ": "}},
        {"richLink": {"richLinkProperties": {"title": "Plan", "uri": "https://docs.google.com/x"}}},
        {"inlineObjectElement": {"inlineObjectId": "i1"}},
        {"inlineObjectElement": {"inlineObjectId": "i2"}},
        {"textRun": {"content": "\n"}},
    ]
    tab = _tab([{"paragraph": {"elements": elements, "positionedObjectIds": ["p1"]}}])
    tab["documentTab"]["inlineObjects"] = {
        "i1": {"inlineObjectProperties": {"embeddedObject": {"title": "Chart"}}},
        "i2": {"inlineObjectProperties": {"embeddedObject": {}}},
    }
    tab["documentTab"]["positionedObjects"] = {
        "p1": {"positionedObjectProperties": {"embeddedObject": {"description": "Logo"}}}}
    api.get.return_value.execute.return_value = {"tabs": [tab]}
    assert tool.read_document("x") == (
        "[image: Logo]\nOwner Ann <ann@example.com>, bob@example.com by Jan 5, 2027: "
        "[Plan](https://docs.google.com/x)[image: Chart][image]\n"
    )


def test_create_still_names_the_document_when_filling_it_fails(docs):
    tool, api = docs
    api.create.return_value.execute.return_value = {"documentId": "new1"}
    api.batchUpdate.return_value.execute.side_effect = RuntimeError("quota")
    result = tool.create_document("Summary", "Hello")
    assert (result["document_id"], result["error"]) == ("new1", "quota")
    assert "success" not in result


@pytest.mark.parametrize("subject, hint", [(None, True), ("ann@example.com", False)])
def test_create_with_a_bare_service_account_says_what_to_do(monkeypatch, subject, hint):
    for var in ("GOOGLE_DOCS_CREDENTIALS", "GOOGLE_DOCS_TOKEN", "GOOGLE_DOCS_FOLDER_ID",
                "GOOGLE_SERVICE_ACCOUNT_SUBJECT"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_FILE", "key.json")
    if subject:
        monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_SUBJECT", subject)
    tool = GoogleDocsTool()
    tool._service = MagicMock()
    tool._service.documents.return_value.create.return_value.execute.side_effect = RuntimeError("forbidden")
    error = tool.create_document("Summary")["error"]
    assert error.startswith("forbidden")
    assert ("GOOGLE_SERVICE_ACCOUNT_SUBJECT" in error) is hint


def test_errors_are_returned(docs):
    tool, api = docs
    api.get.return_value.execute.side_effect = RuntimeError("no access")
    assert tool.read_document("x") == {"error": "no access"}
    assert "error" in tool.read_document("")
    assert "error" in tool.append_text("x", "")
    assert "error" in tool.create_document("")


def test_exported():
    assert praisonai_tools.GoogleDocsTool is GoogleDocsTool
    assert callable(praisonai_tools.read_google_doc) and callable(praisonai_tools.create_google_doc)
