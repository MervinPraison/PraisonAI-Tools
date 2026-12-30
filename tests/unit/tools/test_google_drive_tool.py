"""Unit tests for GoogleDriveTool (fake Drive service, no network)."""

import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest

import praisonai_tools
from praisonai_tools.tools.google_drive_tool import GoogleDriveTool


@pytest.fixture
def drive(monkeypatch):
    http = ModuleType("googleapiclient.http")
    http.MediaFileUpload = lambda path, resumable: ("media", path, resumable)
    monkeypatch.setitem(sys.modules, "googleapiclient", ModuleType("googleapiclient"))
    monkeypatch.setitem(sys.modules, "googleapiclient.http", http)
    tool = GoogleDriveTool()
    tool._service = MagicMock()
    return tool, tool._service.files.return_value


def test_upload_puts_the_file_in_the_folder(drive, tmp_path):
    tool, files = drive
    path = tmp_path / "report.pdf"
    path.write_bytes(b"%PDF")
    files.create.return_value.execute.return_value = {
        "id": "f1", "name": "March.pdf", "webViewLink": "https://drive.google.com/file/d/f1/view"}
    result = tool.run(
        action="upload", file_path=str(path), name="March.pdf",
        folder_id="https://drive.google.com/drive/u/0/folders/dir-1_2?usp=sharing",
    )
    assert result == {
        "success": True, "id": "f1", "name": "March.pdf", "url": "https://drive.google.com/file/d/f1/view"}
    files.create.assert_called_once_with(
        body={"name": "March.pdf", "parents": ["dir-1_2"]}, media_body=("media", str(path), True),
        fields="id, name, webViewLink", supportsAllDrives=True,
    )


def test_upload_keeps_the_local_name_and_takes_an_empty_file(drive, tmp_path):
    tool, files = drive
    (tmp_path / "empty.txt").touch()
    files.create.return_value.execute.return_value = {"id": "f1"}
    assert tool.upload(str(tmp_path / "empty.txt"))["success"]
    kwargs = files.create.call_args.kwargs
    assert kwargs["body"] == {"name": "empty.txt"}
    assert kwargs["media_body"][2] is False  # Google refuses an empty file sent in parts.


def test_upload_needs_a_file_that_is_there(drive, tmp_path):
    tool, files = drive
    assert tool.upload("") == {"error": "file_path is required"}
    assert "File not found" in tool.upload(str(tmp_path / "none.txt"))["error"]
    assert "File not found" in tool.upload(str(tmp_path))["error"]
    files.create.assert_not_called()


@pytest.mark.parametrize("answer, hint", [
    ("Request had insufficient authentication scopes.", "https://www.googleapis.com/auth/drive"),
    ("Service Accounts do not have storage quota.", "folder_id"),
])
def test_upload_says_what_to_do(drive, tmp_path, answer, hint):
    tool, files = drive
    (tmp_path / "a.txt").write_text("a")
    files.create.return_value.execute.side_effect = RuntimeError(answer)
    error = tool.upload(str(tmp_path / "a.txt"))["error"]
    assert error.startswith(answer) and hint in error


def test_upload_asks_first():
    assert GoogleDriveTool.approval_actions["upload"] == "medium"


def test_search_takes_quotes_and_backslashes(drive):
    tool, files = drive
    tool.search("Ann's \\ notes")
    assert files.list.call_args.kwargs["q"] == r"name contains 'Ann\'s \\ notes'"


def test_files_of_shared_drives_are_found(drive, caplog):
    tool, files = drive
    files.list.return_value.execute.return_value = {"files": [{"id": "f1"}]}
    assert tool.list_files() == tool.search("x") == [{"id": "f1"}]
    assert files.list.call_count == 2
    for call in files.list.call_args_list:
        assert call.kwargs["supportsAllDrives"] and call.kwargs["includeItemsFromAllDrives"]
        assert call.kwargs["corpora"] == "allDrives"  # the default leaves out files not opened yet
        assert "incompleteSearch" in call.kwargs["fields"]
    assert "may be missing" not in caplog.text
    files.list.return_value.execute.return_value = {"files": [], "incompleteSearch": True}
    assert tool.search("x") == []
    assert "may be missing" in caplog.text
    tool.get_file("f1")
    files.get.assert_called_once_with(fileId="f1", supportsAllDrives=True)


def test_exported():
    assert praisonai_tools.GoogleDriveTool is GoogleDriveTool
    assert callable(praisonai_tools.upload_drive_file)
