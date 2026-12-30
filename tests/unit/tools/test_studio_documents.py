"""Studio whiteboard, sheet, and excalidraw document store (#6771 port)."""

import pytest

from praisonai_tools.tools import _studio_documents as studio


@pytest.fixture(autouse=True)
def _clean_store():
    studio.clear_studio()
    yield
    studio.clear_studio()


def test_whiteboard_round_trip():
    scope = "sess-a"
    created = studio.whiteboard_create(
        "Retro",
        [
            {"id": "a", "type": "sticky", "text": "Slow deploys", "x": 20, "y": 20},
            {"id": "b", "type": "sticky", "text": "Ship a checklist", "x": 240, "y": 20},
            {"type": "arrow", "from": "a", "to": "b"},
        ],
        scope=scope,
    )
    assert created["kind"] == "whiteboard"
    assert created["document"]["title"] == "Retro"
    assert len(created["document"]["items"]) == 3
    assert "```whiteboard" in created["markdown"]
    assert " id=" not in created["markdown"]
    updated = studio.whiteboard_update(created["id"], "a", scope=scope, text="Deploys")
    sticky = next(i for i in updated["document"]["items"] if i["id"] == "a")
    assert sticky["text"] == "Deploys"
    again = studio.whiteboard_add(
        created["id"],
        [{"type": "text", "text": "Theme", "x": 20, "y": 0}],
        scope=scope,
    )
    assert len(again["document"]["items"]) == 4


def test_sheet_formulas():
    book = studio.sheet_create(
        "Budget",
        [
            {
                "name": "Q1",
                "headers": ["Item", "Amount"],
                "rows": [["Ads", "100"], ["Tools", "40"], ["Total", "=SUM(B2:B3)"]],
            }
        ],
        scope="s1",
    )
    values = book["document"]["tabs"][0]["values"]
    assert values[3][1] == 140
    edited = studio.sheet_set_cells(book["id"], "Q1", {"B2": "250"}, scope="s1")
    assert edited["document"]["tabs"][0]["values"][3][1] == 290


def test_scopes_are_isolated():
    a = studio.whiteboard_create("A", [], scope="one")
    b = studio.whiteboard_create("B", [], scope="two")
    assert a["id"] != b["id"]
    with pytest.raises(KeyError):
        studio.whiteboard_get(a["id"], scope="two")


def test_excalidraw_scene():
    scene = studio.excalidraw_create(
        "Launch",
        [
            {"type": "rectangle", "x": 40, "y": 40, "width": 180, "height": 90, "text": "Idea"},
            {"type": "arrow", "x": 220, "y": 80, "width": 80, "height": 0},
        ],
        scope="z",
    )
    assert scene["kind"] == "excalidraw"
    assert "```excalidraw" in scene["markdown"]
    assert "items" not in scene["document"]


def test_sheet_batch_rolls_back_on_invalid_cell():
    book = studio.sheet_create("B", [{"name": "T", "headers": ["A"], "rows": [["1"]]}], scope="rb")
    with pytest.raises(ValueError):
        studio.sheet_set_cells(book["id"], "T", {"A1": "2", "A0": "bad"}, scope="rb")
    again = studio.sheet_get(book["id"], scope="rb")
    assert again["document"]["tabs"][0]["grid"][1][0] == "1"


def test_sum_propagates_div_zero():
    book = studio.sheet_create(
        "M",
        [{"name": "S1", "cells": {"A1": "=1/0", "A2": "=SUM(A1)"}}],
        scope="sum",
    )
    values = book["document"]["tabs"][0]["values"]
    assert values[0][0] == "#DIV/0"
    assert values[1][0] == "#DIV/0"


def test_arrow_label_for_ui():
    created = studio.whiteboard_create(
        "L",
        [{"type": "arrow", "from": "a", "to": "b", "label": "go"}],
        scope="arr",
    )
    arrow = next(i for i in created["document"]["items"] if i["type"] == "arrow")
    assert arrow.get("label") == "go"
    updated = studio.whiteboard_update(
        created["id"], arrow["id"], scope="arr", text="next"
    )
    arrow2 = next(i for i in updated["document"]["items"] if i["type"] == "arrow")
    assert arrow2.get("label") == "next"


def test_sum_ignores_hash_text_cells():
    book = studio.sheet_create(
        "H",
        [{"name": "T", "cells": {"A1": "# Items", "A2": "10", "A3": "=SUM(A1:A2)"}}],
        scope="hash",
    )
    assert book["document"]["tabs"][0]["values"][2][0] == 10


def test_tools_run_interface():
    from praisonai_tools.tools.studio_whiteboard_tool import StudioWhiteboardTool
    from praisonai_tools.tools.studio_sheet_tool import StudioSheetTool

    wb = StudioWhiteboardTool(session_id="tool-test")
    out = wb.run(action="create", title="Plan", items=[{"type": "sticky", "text": "Hi", "x": 1, "y": 2}])
    assert "```whiteboard" in out["markdown"]

    sh = StudioSheetTool(session_id="tool-test")
    book = sh.run(
        action="create",
        title="T",
        tabs=[{"name": "S1", "headers": ["X"], "rows": [["1"], ["=SUM(A2:A2)"]]}],
    )
    assert book["document"]["tabs"][0]["values"][1][0] == 1