"""Code, shop and document tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "GitHubTool": [
        "search_repos -> search_repos(query, limit)",
        "list_repos -> list_repos(limit)",
        "get_repo -> get_repo(repo)",
        "list_issues -> list_issues(repo, state, limit)",
        "get_issue -> get_issue(repo, number)",
        "create_issue -> create_issue(repo, title, body, labels, assignees)",
        "list_prs -> list_pull_requests(repo, state, limit)",
        "get_file -> get_file(repo, path, ref)",
        "list_branches -> list_branches(repo)",
    ],
    "DaytonaTool": [
        "list_workspaces -> list_workspaces()",
        "create_workspace -> create_workspace(name, repository)",
        "delete_workspace -> delete_workspace(workspace_id)",
    ],
    "NotionTool": [
        "search -> search(query, limit)",
        "get_page -> get_page(page_id)",
        "get_page_content -> get_page_content(page_id, include_nested)",
        "get_block_children -> get_block_children(block_id, limit)",
        "create_page -> create_page(parent_id, title, content, parent_type, properties)",
        "append_blocks -> append_blocks(block_id, content, blocks)",
        "update_block -> update_block(block_id, text=content, checked, block_type)",
        "delete_block -> delete_block(block_id)",
        "create_database -> create_database(parent_id, title, columns)",
        "query_database -> query_database(database_id, filter_obj, sorts, limit)",
        "get_database -> get_database(database_id)",
    ],
    "ShopifyTool": [
        "list_products -> list_products(limit)",
        "get_product -> get_product(product_id)",
        "list_orders -> list_orders(limit, status)",
        "get_order -> get_order(order_id)",
    ],
    "FirefliesTool": [
        "list_recent_meetings -> list_recent_meetings(limit, after)",
        "get_transcript -> get_transcript(meeting_id)",
        "search -> search(keywords, limit)",
    ],
    "TrelloTool": [
        "list_boards -> list_boards()",
        "get_board -> get_board(board_id)",
        "list_lists -> list_lists(board_id)",
        "list_cards -> list_cards(list_id)",
        "create_card -> create_card(list_id, name, desc)",
        "get_card -> get_card(card_id)",
    ],
    "BitbucketTool": [
        "list_repos -> list_repos(workspace)",
        "get_repo -> get_repo(workspace, repo_slug)",
        "list_prs -> list_prs(workspace, repo_slug)",
    ],
    "AirflowTool": [
        "list_dags -> list_dags()",
        "get_dag -> get_dag(dag_id)",
        "trigger_dag -> trigger_dag(dag_id, conf)",
        "pause_dag -> pause_dag(dag_id)",
        "unpause_dag -> unpause_dag(dag_id)",
    ],
    "GoogleSheetsTool": [
        "read -> read(spreadsheet_id, range_name)",
        "write -> write(spreadsheet_id, range_name, values)",
        "append -> append(spreadsheet_id, range_name, values)",
    ],
    "StripeTool": [
        "get_customer -> get_customer(customer_id)",
        "get_payment_intent -> get_payment_intent(payment_intent_id)",
        "list_payment_links -> list_payment_links(limit)",
        "create_payment_link -> create_payment_link(price_id, quantity, correlation_id, idempotency_key)",
    ],
    "HubSpotTool": [
        "search_contacts -> search_contacts(query, limit)",
        "get_contact -> get_contact(contact_id, properties)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])
