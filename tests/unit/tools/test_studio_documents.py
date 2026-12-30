"""Studio whiteboard and sheet document store (#6771 port)."""

import json

import pytest

from praisonai_tools.tools import _studio_documents as studio
from praisonai_tools.tools.studio_sheet_tool import StudioSheetTool
from praisonai_tools.tools.studio_whiteboard_tool import StudioWhiteboardTool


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
    wb = StudioWhiteboardTool(session_id="tool-test")
    out = wb.run(action="create", title="Plan", items=[{"type": "sticky", "text": "Hi", "x": 1, "y": 2}])
    assert "```whiteboard" in out["markdown"]

    sh = StudioSheetTool(session_id="tool-test")
    book = sh.run(
        action="create",
        title="T",
        tabs=[{"name": "S1", "headers": ["X"], "rows": [["1"], ["=SUM(A2:A2)"]]}],
    )
    sheet = json.loads(book["markdown"].split("\n")[1])
    assert sheet["tabs"][0]["values"] == [["X"], [1], [1]]
    assert "document" not in book


def test_tools_of_two_sessions_do_not_share_documents(monkeypatch):
    monkeypatch.delenv("PRAISONAI_STUDIO_SCOPE", raising=False)
    monkeypatch.delenv("PRAISONAI_SESSION_ID", raising=False)
    owner = StudioWhiteboardTool(session_id="a" * 200)
    board = owner.run(action="create", title="Plan")["id"]
    assert "error" not in StudioWhiteboardTool(session_id="a" * 200).run(action="get", board_id=board)
    for other in (StudioWhiteboardTool(session_id="a" * 199 + "b"), StudioWhiteboardTool()):
        assert "error" in other.run(action="get", board_id=board)
        assert "error" in other.run(action="get", board_id=board, session_id="a" * 200)
    alone = StudioWhiteboardTool()
    board = alone.run(action="create", title="Mine")["id"]
    assert alone.run(action="get", board_id=board)["title"] == "Mine"
    assert "error" in StudioWhiteboardTool().run(action="get", board_id=board)


def test_old_documents_and_sessions_make_room(monkeypatch):
    monkeypatch.setattr(studio, "MAX_DOCUMENTS", 2)
    monkeypatch.setattr(studio, "MAX_SCOPES", 2)
    ids = [studio.whiteboard_create(str(n), scope="a")["id"] for n in range(3)]
    with pytest.raises(KeyError):
        studio.whiteboard_get(ids[0], scope="a")
    studio.whiteboard_create("b", scope="b")
    studio.whiteboard_get(ids[2], scope="a")
    studio.whiteboard_create("c", scope="c")
    assert list(studio._stores) == ["a", "c"]


def test_numbers_stay_valid_json():
    board = studio.whiteboard_create("N", [{"id": "a", "x": float("inf"), "y": "nan"}], scope="n")
    book = studio.sheet_create("N", [{"cells": {"A1": "nan", "A2": "1" + "0" * 308 + ".0", "A3": "=A2*10", "A4": "=SUM(A1:A1)"}}], scope="n")
    for out in (board, book):
        json.loads(out["markdown"].split("\n")[1], parse_constant=pytest.fail)
    assert [row[0] for row in book["document"]["tabs"][0]["values"]][2:] == ["#ERR", 0]


def test_items_keep_their_rules_and_ids():
    board = studio.whiteboard_create("R", [{"id": "a", "text": "x"}], scope="r")["id"]
    item = studio.whiteboard_update(board, "a", scope="r", text="y" * 5000, x="bad")["document"]["items"][0]
    assert len(item["text"]) == 2000 and item["x"] == 40
    with pytest.raises(ValueError):
        studio.whiteboard_add(board, [{"id": "b"}, {"id": "a"}], scope="r")
    assert len(studio.whiteboard_get(board, scope="r")["document"]["items"]) == 1


def test_heavy_formulas_do_not_spoil_plain_cells():
    rows = [["1"] * 50 for _ in range(200)]
    for column in range(4):
        rows[0][column] = "=SUM(A2:AX200)"
    values = studio.sheet_create("H", [{"rows": rows}], scope="h")["document"]["tabs"][0]["values"]
    assert values[0][:4] == [9950] * 4 and values[199] == [1] * 50


def test_long_formula_chains_have_values():
    cells = {f"A{n}": f"=A{n + 1}+1" for n in range(1, 200)}
    chain = studio.sheet_create("C", [{"cells": {**cells, "A200": "1"}}], scope="c")["document"]["tabs"][0]["values"]
    assert [row[0] for row in chain] == list(range(200, 0, -1))
    cells = {f"A{n}": f"=SUM(A{n + 1})" for n in range(1, 200)}
    cycle = studio.sheet_create("C", [{"cells": {**cells, "A200": "=SUM(A1)"}}], scope="c")["document"]["tabs"][0]["values"]
    assert {row[0] for row in cycle} == {"#CYCLE"}


def test_quoted_text_is_not_a_cell():
    book = studio.sheet_create("Q", [{"cells": {"A1": '="A2"', "A2": "=A1"}}], scope="q")
    assert book["document"]["tabs"][0]["values"] == [["A2"], ["A2"]]


def test_formula_work_is_bounded(monkeypatch):
    monkeypatch.setattr(studio, "MAX_FORMULA_READS", 5)
    cells = {"A1": "1", "A2": "2", "B1": "=SUM(A1:A2)", "B2": "=SUM(A1:A2,A1:A2)", "C1": "3", "C2": "=A1"}
    values = studio.sheet_create("W", [{"cells": cells}], scope="w")["document"]["tabs"][0]["values"]
    assert values == [[1, 3, 3], [2, "#ERR", "#ERR"]]
