"""Unit tests for meeting_tools.

All external clients (OpenAI, Chroma) are mocked so no network or heavy
dependency is required. The SQLite persistence is redirected to a temp dir.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from praisonai_tools.tools import meeting_tools as mt


@pytest.fixture(autouse=True)
def _isolated_app_dir(tmp_path, monkeypatch):
    """Point the meetings DB and vector store at a temp dir per test."""
    monkeypatch.setenv("PRAISONAI_MEETINGS_DIR", str(tmp_path))
    monkeypatch.setenv("PRAISONAI_MEETINGS_DB", str(tmp_path / "meetings.db"))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    yield


# ── transcribe_file ─────────────────────────────────────────────────


class TestTranscribeFile:
    def test_missing_file(self):
        result = mt.transcribe_file.__wrapped__("/no/such/file.mp3")
        assert "error" in result
        assert "not found" in result["error"].lower()

    def _fake_response(self):
        return SimpleNamespace(
            text="Good morning everyone",
            duration=12.5,
            language="en",
            segments=[
                SimpleNamespace(start=0.0, end=4.2, text="Good morning everyone"),
            ],
        )

    def test_success(self, tmp_path):
        audio = tmp_path / "a.mp3"
        audio.write_bytes(b"fake")
        client = MagicMock()
        client.audio.transcriptions.create.return_value = self._fake_response()
        with patch.object(mt, "_get_openai_client", return_value=client):
            result = mt.transcribe_file.__wrapped__(str(audio))
        assert result["text"] == "Good morning everyone"
        assert result["language"] == "en"
        assert result["duration_seconds"] == 12.5
        assert result["segments"][0]["start"] == 0.0
        assert result["segments"][0]["end"] == 4.2

    def test_403_error_mapping(self, tmp_path):
        audio = tmp_path / "a.mp3"
        audio.write_bytes(b"fake")
        exc = Exception("403 forbidden")
        setattr(exc, "status_code", 403)
        client = MagicMock()
        client.audio.transcriptions.create.side_effect = exc
        with patch.object(mt, "_get_openai_client", return_value=client):
            result = mt.transcribe_file.__wrapped__(str(audio))
        assert "403" in result["error"] or "permission" in result["error"].lower()

    def test_timeout_retries_once_then_fails(self, tmp_path):
        audio = tmp_path / "a.mp3"
        audio.write_bytes(b"fake")

        class TimeoutError_(Exception):
            pass

        client = MagicMock()
        client.audio.transcriptions.create.side_effect = TimeoutError_("timeout")
        with patch.object(mt, "_get_openai_client", return_value=client):
            result = mt.transcribe_file.__wrapped__(str(audio))
        assert "timed out" in result["error"].lower()
        assert client.audio.transcriptions.create.call_count == 2

    def test_empty_audio(self, tmp_path):
        audio = tmp_path / "a.mp3"
        audio.write_bytes(b"fake")
        client = MagicMock()
        client.audio.transcriptions.create.return_value = SimpleNamespace(
            text="", duration=0.0, language="en", segments=[]
        )
        with patch.object(mt, "_get_openai_client", return_value=client):
            result = mt.transcribe_file.__wrapped__(str(audio))
        assert result["error"] == "No speech detected in recording"


# ── transcribe_file once whisper-1 is gone ──────────────────────────


class _APIError(Exception):
    def __init__(self, status, code, message):
        super().__init__(f"Error code: {status} - {message}")
        self.status_code = status
        self.code = code
        self.body = {"code": code, "message": message}


def _retired(model="whisper-1"):
    return _APIError(404, "model_not_found", f"The model `{model}` does not exist")


class TestWhisperRetired:
    @pytest.fixture(autouse=True)
    def _audio(self, tmp_path, monkeypatch):
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        self.audio = tmp_path / "a.mp3"
        self.audio.write_bytes(b"fake")

    def _run(self, *outcomes):
        client = MagicMock()
        create = client.audio.transcriptions.create
        create.side_effect = list(outcomes)
        with patch.object(mt, "_get_openai_client", return_value=client):
            result = mt.transcribe_file.__wrapped__(str(self.audio))
        requests = [dict(call.kwargs) for call in create.call_args_list]
        for request in requests:
            del request["file"]
        return result, requests

    TIMED = {
        "model": "whisper-1",
        "response_format": "verbose_json",
        "timestamp_granularities": ["segment"],
    }
    TEXT_ONLY = {"model": "gpt-transcribe", "response_format": "json"}

    def _text_response(self):
        return SimpleNamespace(
            text="All about apple pie", languages=[SimpleNamespace(code="en")]
        )

    def test_whisper_is_still_used_while_it_answers(self):
        response = SimpleNamespace(
            text="Hi",
            duration=1.0,
            language="english",
            segments=[SimpleNamespace(start=0.0, end=1.0, text="Hi")],
        )
        result, requests = self._run(response)
        assert requests == [self.TIMED]
        assert "warning" not in result
        assert len(result["segments"]) == 1

    def test_falls_back_to_text_with_warning(self):
        result, requests = self._run(_retired(), self._text_response())
        assert requests == [self.TIMED, self.TEXT_ONLY]
        assert result["text"] == "All about apple pie"
        assert result["segments"] == []
        assert result["language"] == "en"
        for hint in ("timestamps", "faster-whisper", "OPENAI_BASE_URL"):
            assert hint in result["warning"]

    def test_fallback_failure_is_reported_without_looping(self):
        result, requests = self._run(_retired(), _retired("gpt-transcribe"))
        assert requests == [self.TIMED, self.TEXT_ONLY]
        assert "gpt-transcribe" in result["error"]

    def test_compatible_server_is_not_asked_for_another_model(self, monkeypatch):
        monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:8000/v1")
        result, requests = self._run(_retired())
        assert requests == [self.TIMED]
        assert "whisper-1" in result["error"]

    def test_other_404_does_not_fall_back(self):
        result, requests = self._run(_APIError(404, None, "Not Found"))
        assert requests == [self.TIMED]
        assert "error" in result

    def test_text_alone_can_be_indexed_and_searched(self):
        transcribed, _ = self._run(_retired(), self._text_response())
        coll = _FakeCollection()
        meta = {
            "transcript": transcribed["text"],
            "segments": transcribed["segments"],
        }
        mid = mt.save_meeting.__wrapped__(title="M", metadata=meta)["meeting_id"]
        with patch.object(mt, "_get_vector_collection", return_value=coll), patch.object(
            mt, "_embed", side_effect=lambda texts: [[1.0, 0.0] for _ in texts]
        ):
            assert mt.index_meeting.__wrapped__(mid) == {"chunks_indexed": 1}
            hit = mt.search_meetings.__wrapped__("apple", limit=1)[0]
        assert hit["snippet"] == "All about apple pie"
        assert (hit["timestamp_start"], hit["timestamp_end"]) == (0.0, 0.0)


# ── chat request ────────────────────────────────────────────────────


def test_chat_request_uses_parameters_the_model_accepts():
    client = MagicMock()
    message = SimpleNamespace(content='{"action_items": []}')
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=message)]
    )
    with patch.object(mt, "_get_openai_client", return_value=client):
        assert mt.extract_action_items.__wrapped__("hello") == {"action_items": []}
    request = client.chat.completions.create.call_args.kwargs
    assert request["model"] == "gpt-6-luna"
    assert request["reasoning_effort"] == "none"
    assert request["temperature"] == 0
    assert request["response_format"] == {"type": "json_object"}


# ── Meetings CRUD ───────────────────────────────────────────────────


class TestMeetingsCRUD:
    def test_save_and_get(self):
        saved = mt.save_meeting.__wrapped__(
            title="Weekly standup", source="file.mp3", metadata={"team": "eng"}
        )
        mid = saved["meeting_id"]
        assert mid
        record = mt.get_meeting.__wrapped__(mid)
        assert record["title"] == "Weekly standup"
        assert record["source"] == "file.mp3"
        assert record["metadata"] == {"team": "eng"}

    def test_save_requires_title(self):
        assert "error" in mt.save_meeting.__wrapped__(title="")

    def test_get_not_found(self):
        assert "error" in mt.get_meeting.__wrapped__("nope")

    def test_list(self):
        mt.save_meeting.__wrapped__(title="A")
        mt.save_meeting.__wrapped__(title="B")
        meetings = mt.list_meetings.__wrapped__(limit=10, offset=0)
        assert len(meetings) == 2
        titles = {m["title"] for m in meetings}
        assert titles == {"A", "B"}

    def test_list_pagination(self):
        for i in range(3):
            mt.save_meeting.__wrapped__(title=f"M{i}")
        page = mt.list_meetings.__wrapped__(limit=1, offset=1)
        assert len(page) == 1


# ── summarize_transcript ────────────────────────────────────────────


class TestSummarize:
    def test_requires_transcript(self):
        assert "error" in mt.summarize_transcript.__wrapped__("")

    def test_single_chunk(self):
        payload = {
            "summary": "It was a good meeting.",
            "decisions": ["Ship on Friday"],
            "topics": ["release"],
            "key_quotes": [{"speaker": "Alex", "quote": "Ship it"}],
        }
        with patch.object(mt, "_chat_json", return_value=payload):
            result = mt.summarize_transcript.__wrapped__("short transcript")
        assert result["summary"] == "It was a good meeting."
        assert result["decisions"] == ["Ship on Friday"]
        assert result["topics"] == ["release"]
        assert result["key_quotes"][0]["quote"] == "Ship it"

    def test_map_reduce_merges_chunks(self):
        long_text = "word " * 8000  # forces multiple summary chunks
        calls = []

        def fake_chat(system, user):
            idx = len(calls)
            calls.append(user)
            return {
                "summary": f"para{idx}",
                "decisions": [f"d{idx}"],
                "topics": ["t"],
                "key_quotes": [{"speaker": None, "quote": f"q{idx}"}],
            }

        with patch.object(mt, "_chat_json", side_effect=fake_chat):
            result = mt.summarize_transcript.__wrapped__(long_text)

        assert len(calls) > 1
        assert "para0" in result["summary"]
        assert "t" in result["topics"]  # deduped
        assert result["topics"].count("t") == 1
        assert len(result["decisions"]) == len(calls)


# ── extract_action_items ────────────────────────────────────────────


class TestActionItems:
    def test_requires_transcript(self):
        assert "error" in mt.extract_action_items.__wrapped__("")

    def test_returns_valid_schema(self):
        payload = {
            "action_items": [
                {
                    "description": "Fix API bug",
                    "owner": "Alex",
                    "due_date": "2026-09-05",
                    "priority": "high",
                }
            ]
        }
        with patch.object(mt, "_chat_json", return_value=payload):
            result = mt.extract_action_items.__wrapped__("transcript")
        item = result["action_items"][0]
        assert set(item.keys()) == {"description", "owner", "due_date", "priority"}
        assert item["owner"] == "Alex"

    def test_handles_empty(self):
        with patch.object(mt, "_chat_json", return_value={}):
            result = mt.extract_action_items.__wrapped__("transcript")
        assert result["action_items"] == []


# ── Fake in-memory vector collection ────────────────────────────────


class _FakeCollection:
    """Minimal Chroma-like collection using cosine-ish distance on tags."""

    def __init__(self):
        self.store = {}  # id -> (document, metadata, embedding)

    def delete(self, where=None):
        if not where:
            self.store.clear()
            return
        mid = where.get("meeting_id")
        for k in [k for k, v in self.store.items() if v[1].get("meeting_id") == mid]:
            del self.store[k]

    def add(self, ids, documents, embeddings, metadatas):
        for i, _id in enumerate(ids):
            self.store[_id] = (documents[i], metadatas[i], embeddings[i])

    def query(self, query_embeddings, n_results):
        q = query_embeddings[0]

        def dist(emb):
            return sum((a - b) ** 2 for a, b in zip(q, emb))

        ranked = sorted(self.store.items(), key=lambda kv: dist(kv[1][2]))
        ranked = ranked[:n_results]
        return {
            "documents": [[v[0] for _, v in ranked]],
            "metadatas": [[v[1] for _, v in ranked]],
            "distances": [[dist(v[2]) for _, v in ranked]],
        }


class TestIndexAndSearch:
    def _embed_map(self):
        # deterministic embeddings keyed by content keyword
        def fake_embed(texts):
            out = []
            for t in texts:
                if "apple" in t.lower():
                    out.append([1.0, 0.0])
                elif "banana" in t.lower():
                    out.append([0.0, 1.0])
                else:
                    out.append([0.5, 0.5])
            return out

        return fake_embed

    def test_index_and_rank(self):
        coll = _FakeCollection()
        m1 = mt.save_meeting.__wrapped__(title="Apple meeting")["meeting_id"]
        m2 = mt.save_meeting.__wrapped__(title="Banana meeting")["meeting_id"]
        with patch.object(mt, "_get_vector_collection", return_value=coll), patch.object(
            mt, "_embed", side_effect=self._embed_map()
        ):
            mt.index_meeting.__wrapped__(m1, transcript="all about apple pie")
            mt.index_meeting.__wrapped__(m2, transcript="all about banana bread")
            results = mt.search_meetings.__wrapped__("apple", limit=2)

        assert results[0]["meeting_id"] == m1
        assert results[0]["score"] is not None
        assert results[0]["title"] == "Apple meeting"

    def test_reindex_does_not_duplicate(self):
        coll = _FakeCollection()
        mid = mt.save_meeting.__wrapped__(title="M")["meeting_id"]
        with patch.object(mt, "_get_vector_collection", return_value=coll), patch.object(
            mt, "_embed", side_effect=self._embed_map()
        ):
            r1 = mt.index_meeting.__wrapped__(mid, transcript="apple " * 600)
            count_after_first = len(coll.store)
            r2 = mt.index_meeting.__wrapped__(mid, transcript="apple " * 600)
            count_after_second = len(coll.store)

        assert r1["chunks_indexed"] == r2["chunks_indexed"]
        assert count_after_first == count_after_second

    def test_index_missing_transcript(self):
        mid = mt.save_meeting.__wrapped__(title="M")["meeting_id"]
        result = mt.index_meeting.__wrapped__(mid)
        assert "error" in result

    def test_search_requires_query(self):
        assert "error" in mt.search_meetings.__wrapped__("")[0]

    def test_segments_map_to_chunk_timestamps(self):
        coll = _FakeCollection()
        mid = mt.save_meeting.__wrapped__(title="Timed")["meeting_id"]
        segments = [
            {"start": 0.0, "end": 5.0, "text": "apple " * 200},
            {"start": 5.0, "end": 12.0, "text": "banana " * 200},
        ]
        transcript = " ".join(s["text"].strip() for s in segments)
        with patch.object(mt, "_get_vector_collection", return_value=coll), patch.object(
            mt, "_embed", side_effect=self._embed_map()
        ):
            mt.index_meeting.__wrapped__(mid, transcript=transcript, segments=segments)
            results = mt.search_meetings.__wrapped__("banana", limit=1)

        assert results[0]["meeting_id"] == mid
        # The best match ("banana") must carry a non-zero timestamp derived
        # from the second segment, not the recording start.
        assert results[0]["timestamp_start"] > 0.0
        assert results[0]["timestamp_end"] >= results[0]["timestamp_start"]

    def test_failed_reindex_preserves_existing_chunks(self):
        coll = _FakeCollection()
        mid = mt.save_meeting.__wrapped__(title="M")["meeting_id"]
        with patch.object(mt, "_get_vector_collection", return_value=coll), patch.object(
            mt, "_embed", side_effect=self._embed_map()
        ):
            mt.index_meeting.__wrapped__(mid, transcript="apple " * 600)
        assert len(coll.store) > 0
        original = dict(coll.store)

        def boom(_texts):
            raise RuntimeError("embedding backend down")

        with patch.object(mt, "_get_vector_collection", return_value=coll), patch.object(
            mt, "_embed", side_effect=boom
        ):
            result = mt.index_meeting.__wrapped__(mid, transcript="apple " * 600)

        assert "error" in result
        # Previous chunks must survive a failed re-index.
        assert coll.store == original

    def test_search_score_bounded_for_large_distance(self):
        coll = _FakeCollection()
        mid = mt.save_meeting.__wrapped__(title="Far")["meeting_id"]

        def far_embed(texts):
            # Query and doc are far apart -> squared-L2 distance > 1.
            return [[10.0, 10.0] for _ in texts]

        with patch.object(mt, "_get_vector_collection", return_value=coll), patch.object(
            mt, "_embed", side_effect=lambda t: [[0.0, 0.0] for _ in t]
        ):
            mt.index_meeting.__wrapped__(mid, transcript="apple pie")
        with patch.object(mt, "_get_vector_collection", return_value=coll), patch.object(
            mt, "_embed", side_effect=far_embed
        ):
            results = mt.search_meetings.__wrapped__("pie", limit=1)

        assert 0.0 < results[0]["score"] <= 1.0


# ── Lazy import hygiene ─────────────────────────────────────────────


def test_no_heavy_deps_at_import_time():
    import sys

    # meeting_tools is already imported at top; ensure it did not pull heavy deps.
    mod = sys.modules["praisonai_tools.tools.meeting_tools"]
    src = open(mod.__file__).read()
    # No top-level (unindented) imports of openai/chromadb.
    for line in src.splitlines():
        if line.startswith("import openai") or line.startswith("from openai"):
            raise AssertionError("openai imported at module top level")
        if line.startswith("import chromadb") or line.startswith("from chromadb"):
            raise AssertionError("chromadb imported at module top level")


def test_all_tools_are_registerable():
    import praisonai_tools

    for name in (
        "transcribe_file",
        "save_meeting",
        "get_meeting",
        "list_meetings",
        "summarize_transcript",
        "extract_action_items",
        "index_meeting",
        "search_meetings",
    ):
        exported = getattr(praisonai_tools, name, None)
        assert exported is not None, f"{name} is not exported"
        assert exported is getattr(mt, name), f"{name} export is shadowed"
