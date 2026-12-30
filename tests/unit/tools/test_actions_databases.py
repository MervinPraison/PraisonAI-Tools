"""SQL and document database tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "PostgresTool": [
        "query -> query(sql, limit)",
        "list_tables -> list_tables(schema)",
        "describe_table -> describe_table(table, schema)",
        "execute -> execute(sql)",
    ],
    "MySQLTool": [
        "query -> query(sql, limit)",
        "list_tables -> list_tables()",
        "describe_table -> describe_table(table)",
        "execute -> execute(sql)",
    ],
    "SQLiteTool": [
        "query -> query(sql, limit)",
        "list_tables -> list_tables()",
        "describe_table -> describe_table(table)",
        "execute -> execute(sql)",
    ],
    "Neo4jTool": [
        "query -> query(cypher)",
        "execute -> execute(cypher)",
    ],
    "SurrealDBTool": [
        "query -> query(sql)",
        "create -> create(table, data)",
        "select -> select(table)",
    ],
    "SupabaseTool": [
        "select -> select(table, query, limit)",
        "insert -> insert(table, data)",
        "update -> update(table, data, query)",
        "delete -> delete(table, query)",
        "rpc -> rpc(function, params)",
    ],
    "BigQueryTool": [
        "query -> query(sql)",
        "list_datasets -> list_datasets()",
        "list_tables -> list_tables(dataset)",
    ],
    "CassandraTool": [
        "query -> query(cql)",
        "execute -> execute(cql)",
    ],
    "CouchbaseTool": [
        "get -> get(bucket, key)",
        "upsert -> upsert(bucket, key, value)",
        "query -> query(sql)",
    ],
    "MongoDBTool": [
        "find -> find(collection, query, limit)",
        "find_one -> find_one(collection, query)",
        "insert_one -> insert_one(collection, document)",
        "insert_many -> insert_many(collection, documents)",
        "update_one -> update_one(collection, query, update)",
        "delete_one -> delete_one(collection, query)",
        "count -> count(collection, query)",
        "list_collections -> list_collections()",
    ],
    "ClickHouseTool": [
        "query -> query(sql)",
        "execute -> execute(sql)",
        "list_tables -> list_tables()",
    ],
    "DuckDBTool": [
        "query -> query(sql)",
        "execute -> execute(sql)",
        "list_tables -> list_tables()",
    ],
    "RedshiftTool": [
        "query -> query(sql)",
        "execute -> execute(sql)",
        "list_tables -> list_tables()",
    ],
    "SingleStoreTool": [
        "query -> query(sql)",
        "execute -> execute(sql)",
        "list_tables -> list_tables()",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])
