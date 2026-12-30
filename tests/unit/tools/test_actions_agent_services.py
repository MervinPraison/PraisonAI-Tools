"""Agent service tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

from praisonai_tools import tools

CASES = {
    "AgentFolioTool": [
        "check_behavioral_trust -> check_behavioral_trust(agent_name, task_class, min_trust_score, organization_filter)",
        "verify_delegation_safety -> verify_delegation_safety(agent_name, task_class, task_description, required_trust_level)",
    ],
    "PinchworkTool": [
        "delegate -> delegate(task, skills_required, budget)",
    ],
    "SwarmScoreTool": [
        "load -> load_swarmscore(slug)",
        "verify -> verify_swarmscore(verify_payload)",
        "discover -> get_discovery_manifest()",
    ],
    "InkogTool": [
        "scan -> scan_directory(path, output_format, policy, severity, deep)",
        "skill_scan -> skill_scan(path, output_format, deep, repo)",
        "mcp_scan -> mcp_scan(server_name, output_format, deep, repo)",
    ],
    "ComposioTool": [
        "execute -> execute(action_name, params)",
        "list_actions -> list_actions(app)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])


def test_nexus_shows_its_actions():
    properties = tools.NexusPredictionMarketTool().get_schema()["function"]["parameters"]["properties"]
    assert properties["action"]["enum"] == ["get_market_data", "check_arbitrage", "get_agent_info"]
    assert all(schema.get("description") for schema in properties.values())
