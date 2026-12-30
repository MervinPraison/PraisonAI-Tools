"""Key, file and function stores: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "RedisTool": [
        "get -> get(key)",
        "set -> set(key, value, ex)",
        "delete -> delete(key)",
        "keys -> keys(pattern)",
        "exists -> exists(key)",
        "expire -> expire(key, seconds)",
        "ttl -> ttl(key)",
        "hget -> hget(key, field)",
        "hset -> hset(key, field, value)",
        "hgetall -> hgetall(key)",
        "lpush -> lpush(key, value)",
        "lrange -> lrange(key, start, end)",
        "info -> info()",
    ],
    "GCSTool": [
        "list_buckets -> list_buckets()",
        "list_objects -> list_objects(bucket, prefix, max_results)",
        "upload -> upload(bucket, blob_name, content)",
        "download -> download(bucket, blob_name)",
        "delete -> delete(bucket, blob_name)",
    ],
    "KnowledgeTool": [
        "add -> add_document(doc_id, content, metadata)",
        "search -> search(query, limit)",
        "get -> get_document(doc_id)",
        "delete -> delete_document(doc_id)",
        "list -> list_documents()",
    ],
    "UpstashTool": [
        "get -> get(key)",
        "set -> set(key, value, ex)",
        "delete -> delete(key)",
        "keys -> keys(pattern)",
    ],
    "AWSLambdaTool": [
        "invoke -> invoke(function_name, payload)",
        "list_functions -> list_functions()",
    ],
    "DynamoDBTool": [
        "scan -> scan(table, limit)",
        "get_item -> get_item(table, key)",
        "put_item -> put_item(table, item)",
        "delete_item -> delete_item(table, key)",
        "query -> query(table, key_condition, expression_values)",
        "list_tables -> list_tables()",
    ],
    "FirestoreTool": [
        "list -> list_documents(collection, limit)",
        "get -> get_document(collection, doc_id)",
        "add -> add_document(collection, data)",
        "update -> update_document(collection, doc_id, data)",
        "delete -> delete_document(collection, doc_id)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])
