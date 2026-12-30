"""Vector store and memory tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "PGVectorTool": [
        "search -> search(table, vector, limit, column)",
        "insert -> insert(table, vector, data, column)",
    ],
    "QdrantTool": [
        "search -> search(collection, vector, limit, filter_dict)",
        "upsert -> upsert(collection, points)",
        "delete -> delete(collection, ids)",
        "get_collection -> get_collection(collection)",
        "list_collections -> list_collections()",
        "create_collection -> create_collection(collection, vector_size, distance)",
    ],
    "PineconeTool": [
        "query -> query(vector, top_k, include_metadata, filter_dict)",
        "upsert -> upsert(vectors)",
        "delete -> delete(ids)",
        "describe_index -> describe_index()",
        "list_indexes -> list_indexes()",
    ],
    "ChromaTool": [
        "query -> query(collection, query_texts, query_embeddings, n_results)",
        "add -> add(collection, documents, embeddings, ids, metadatas)",
        "delete -> delete(collection, ids)",
        "get -> get(collection, ids)",
        "list_collections -> list_collections()",
        "create_collection -> create_collection(collection)",
    ],
    "SQLiteVectorTool": [
        "query -> query(collection, query_embeddings, n_results)",
        "add -> add(collection, documents, embeddings, ids, metadatas)",
        "delete -> delete(collection, ids)",
        "get -> get(collection, ids)",
        "list_collections -> list_collections()",
        "create_collection -> create_collection(collection)",
        "count -> count(collection)",
        "clear -> clear(collection)",
    ],
    "LanceDBTool": [
        "search -> search(table, query, vector, limit)",
        "add -> add(table, data)",
        "list_tables -> list_tables()",
    ],
    "MilvusTool": [
        "search -> search(collection, vector, limit)",
        "insert -> insert(collection, data)",
        "list_collections -> list_collections()",
        "get_collection_info -> get_collection_info(collection)",
    ],
    "ZepTool": [
        "add_memory -> add_memory(session_id, content)",
        "get_memory -> get_memory(session_id)",
        "search_memory -> search_memory(session_id, query, limit)",
    ],
    "Mem0Tool": [
        "add -> add(text, user_id)",
        "search -> search(query=text, user_id)",
        "get_all -> get_all(user_id)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])
