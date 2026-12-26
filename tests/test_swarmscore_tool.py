"""Tests for SwarmScore tool integration."""

import json
import pytest
import requests as real_requests
from urllib.parse import urlparse
from unittest.mock import Mock, patch
from praisonai_tools.tools.swarmscore_tool import (
    SwarmScoreTool,
    load_swarmscore_by_slug,
    verify_swarmscore_freshness,
    get_agent_discovery_manifest
)
from praisonai_tools.tools.base import ToolResult


class TestSwarmScoreTool:
    """Test cases for SwarmScoreTool class."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.tool = SwarmScoreTool()
        self.sample_score_data = {
            "score": 85,
            "tier": "gold",
            "jobs_completed": 150,
            "success_rate": 94.5,
            "verify_payload": {
                "signature": "test_signature",
                "timestamp": "2024-01-15T10:30:00Z",
                "agent_id": "test-agent-123"
            }
        }
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_load_swarmscore_success(self, mock_requests):
        """Test successful SwarmScore loading."""
        # Setup mock response
        mock_response = Mock()
        mock_response.json.return_value = self.sample_score_data
        mock_response.raise_for_status.return_value = None
        mock_requests.get.return_value = mock_response
        
        # Execute
        result = self.tool.load_swarmscore("test-agent")
        
        # Verify
        assert result.success is True
        assert result.output == self.sample_score_data
        assert "test-agent" in result.metadata["message"]
        mock_requests.get.assert_called_once()
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_load_swarmscore_slug_url_encoded(self, mock_requests):
        """Slugs with special characters must be URL-encoded to avoid malformed paths."""
        mock_response = Mock()
        mock_response.json.return_value = self.sample_score_data
        mock_response.raise_for_status.return_value = None
        mock_requests.get.return_value = mock_response

        result = self.tool.load_swarmscore("acme/agent one")

        assert result.success is True
        called_url = mock_requests.get.call_args[0][0]
        assert called_url.endswith("/load-by-slug/acme%2Fagent%20one")

    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_load_swarmscore_network_error(self, mock_requests):
        """Test SwarmScore loading with network error."""
        # Setup mock to raise exception
        mock_requests.exceptions = real_requests.exceptions
        mock_requests.get.side_effect = real_requests.exceptions.RequestException("Network error")
        
        # Execute
        result = self.tool.load_swarmscore("test-agent")
        
        # Verify
        assert result.success is False
        assert result.error == "Failed to load SwarmScore: RequestException"
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_load_swarmscore_invalid_json(self, mock_requests):
        """Test SwarmScore loading with invalid JSON response."""
        # Setup mock response with invalid JSON
        mock_response = Mock()
        mock_requests.exceptions = real_requests.exceptions
        mock_response.json.side_effect = json.JSONDecodeError("Invalid JSON", "", 0)
        mock_response.raise_for_status.return_value = None
        mock_requests.get.return_value = mock_response
        
        # Execute
        result = self.tool.load_swarmscore("test-agent")
        
        # Verify
        assert result.success is False
        assert "Invalid response format" in result.error
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_verify_swarmscore_success(self, mock_requests):
        """Test successful SwarmScore verification."""
        # Setup mock response
        verify_data = {"verified": True, "timestamp": "2024-01-15T10:30:00Z"}
        mock_response = Mock()
        mock_response.json.return_value = verify_data
        mock_response.raise_for_status.return_value = None
        mock_requests.post.return_value = mock_response
        
        # Execute
        verify_payload = self.sample_score_data["verify_payload"]
        result = self.tool.verify_swarmscore(verify_payload)
        
        # Verify
        assert result.success is True
        assert result.output == verify_data
        mock_requests.post.assert_called_once()
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_verify_swarmscore_error(self, mock_requests):
        """Test SwarmScore verification with error."""
        # Setup mock to raise exception
        mock_requests.exceptions = real_requests.exceptions
        mock_requests.post.side_effect = real_requests.exceptions.RequestException("Verification failed")
        
        # Execute
        result = self.tool.verify_swarmscore({"test": "payload"})
        
        # Verify
        assert result.success is False
        assert result.error == "Failed to verify SwarmScore: RequestException"
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_get_discovery_manifest_success(self, mock_requests):
        """Test successful discovery manifest retrieval."""
        # Setup mock response
        manifest_data = {
            "agents": ["agent1", "agent2"],
            "capabilities": ["trading", "analysis"],
            "version": "1.0"
        }
        mock_response = Mock()
        mock_response.json.return_value = manifest_data
        mock_response.raise_for_status.return_value = None
        mock_requests.get.return_value = mock_response
        
        # Execute
        result = self.tool.get_discovery_manifest()
        
        # Verify
        assert result.success is True
        assert result.output == manifest_data
        mock_requests.get.assert_called_once()
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_get_discovery_manifest_url_derivation(self, mock_requests):
        """Discovery manifest URL must resolve to the domain root regardless of version prefix."""
        mock_response = Mock()
        mock_response.json.return_value = {"agents": []}
        mock_response.raise_for_status.return_value = None
        mock_requests.get.return_value = mock_response

        for base_url in [
            "https://api.swarmsync.ai/v1/swarmscore/",
            "https://api.swarmsync.ai/v2/swarmscore/",
            "https://staging.swarmsync.ai/api/swarmscore/",
            "https://api.swarmsync.ai/swarmscore",
        ]:
            mock_requests.get.reset_mock()
            tool = SwarmScoreTool(api_base_url=base_url)
            result = tool.get_discovery_manifest()

            assert result.success is True
            called_url = mock_requests.get.call_args[0][0]
            expected_root = f"{urlparse(base_url).scheme}://{urlparse(base_url).netloc}"
            assert called_url == f"{expected_root}/.well-known/agent-card.json"

    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_get_discovery_manifest_error(self, mock_requests):
        """Test discovery manifest retrieval with error."""
        # Setup mock to raise exception
        mock_requests.exceptions = real_requests.exceptions
        mock_requests.get.side_effect = real_requests.exceptions.RequestException("Manifest error")
        
        # Execute
        result = self.tool.get_discovery_manifest()
        
        # Verify
        assert result.success is False
        assert result.error == "Failed to get discovery manifest: RequestException"
    
    def test_run_load_action(self):
        """Test run method with load action."""
        with patch.object(self.tool, 'load_swarmscore') as mock_load:
            mock_load.return_value = ToolResult(output=self.sample_score_data, success=True)
            
            result = self.tool.run("load", slug="test-agent")
            
            assert result.success is True
            mock_load.assert_called_once_with("test-agent")
    
    def test_run_verify_action(self):
        """Test run method with verify action."""
        with patch.object(self.tool, 'verify_swarmscore') as mock_verify:
            mock_verify.return_value = ToolResult(output={"verified": True}, success=True)
            
            verify_payload = {"test": "payload"}
            result = self.tool.run("verify", verify_payload=verify_payload)
            
            assert result.success is True
            mock_verify.assert_called_once_with(verify_payload)
    
    def test_run_discover_action(self):
        """Test run method with discover action."""
        with patch.object(self.tool, 'get_discovery_manifest') as mock_discover:
            mock_discover.return_value = ToolResult(output={"agents": []}, success=True)
            
            result = self.tool.run("discover")
            
            assert result.success is True
            mock_discover.assert_called_once()
    
    def test_run_default_action(self):
        """Bare run() defaults to 'load' and degrades gracefully without a slug."""
        result = self.tool.run()

        assert result.success is False
        assert "Missing required parameter 'slug'" in result.error

    def test_run_invalid_action(self):
        """Test run method with invalid action."""
        result = self.tool.run("invalid_action")
        
        assert result.success is False
        assert "Unknown action" in result.error
    
    def test_run_missing_parameters(self):
        """Test run method with missing required parameters."""
        # Test load without slug
        result = self.tool.run("load")
        assert result.success is False
        assert "Missing required parameter 'slug'" in result.error
        
        # Test verify without verify_payload
        result = self.tool.run("verify")
        assert result.success is False
        assert "Missing required parameter 'verify_payload'" in result.error


class TestStandaloneFunctions:
    """Test cases for standalone utility functions."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.sample_data = {
            "score": 75,
            "tier": "silver",
            "verify_payload": {"test": "payload"}
        }
    
    @patch('praisonai_tools.tools.swarmscore_tool.SwarmScoreTool')
    def test_load_swarmscore_by_slug_success(self, mock_tool_class):
        """Test successful standalone load function."""
        # Setup mock
        mock_tool = Mock()
        mock_tool.load_swarmscore.return_value = ToolResult(
            output=self.sample_data,
            success=True
        )
        mock_tool_class.return_value = mock_tool
        
        # Execute
        result = load_swarmscore_by_slug("test-agent")
        
        # Verify
        assert result == self.sample_data
        mock_tool.load_swarmscore.assert_called_once_with("test-agent")
    
    @patch('praisonai_tools.tools.swarmscore_tool.SwarmScoreTool')
    def test_load_swarmscore_by_slug_failure(self, mock_tool_class):
        """Test standalone load function with failure."""
        # Setup mock
        mock_tool = Mock()
        mock_tool.load_swarmscore.return_value = ToolResult(
            output=None,
            success=False,
            error="Load failed"
        )
        mock_tool_class.return_value = mock_tool
        
        # Execute and verify exception
        with pytest.raises(Exception, match="Load failed"):
            load_swarmscore_by_slug("test-agent")
    
    @patch('praisonai_tools.tools.swarmscore_tool.SwarmScoreTool')
    def test_verify_swarmscore_freshness_success(self, mock_tool_class):
        """Test successful standalone verify function."""
        # Setup mock
        verify_data = {"verified": True}
        mock_tool = Mock()
        mock_tool.verify_swarmscore.return_value = ToolResult(
            output=verify_data,
            success=True
        )
        mock_tool_class.return_value = mock_tool
        
        # Execute
        payload = {"test": "payload"}
        result = verify_swarmscore_freshness(payload)
        
        # Verify
        assert result == verify_data
        mock_tool.verify_swarmscore.assert_called_once_with(payload)
    
    @patch('praisonai_tools.tools.swarmscore_tool.SwarmScoreTool')
    def test_verify_swarmscore_freshness_failure(self, mock_tool_class):
        """Test standalone verify function with failure."""
        # Setup mock
        mock_tool = Mock()
        mock_tool.verify_swarmscore.return_value = ToolResult(
            output=None,
            success=False,
            error="Verification failed"
        )
        mock_tool_class.return_value = mock_tool
        
        # Execute and verify exception
        with pytest.raises(Exception, match="Verification failed"):
            verify_swarmscore_freshness({"test": "payload"})
    
    @patch('praisonai_tools.tools.swarmscore_tool.SwarmScoreTool')
    def test_get_agent_discovery_manifest_success(self, mock_tool_class):
        """Test successful standalone discovery function."""
        # Setup mock
        manifest_data = {"agents": ["test1", "test2"]}
        mock_tool = Mock()
        mock_tool.get_discovery_manifest.return_value = ToolResult(
            output=manifest_data,
            success=True
        )
        mock_tool_class.return_value = mock_tool
        
        # Execute
        result = get_agent_discovery_manifest()
        
        # Verify
        assert result == manifest_data
        mock_tool.get_discovery_manifest.assert_called_once()
    
    @patch('praisonai_tools.tools.swarmscore_tool.SwarmScoreTool')
    def test_get_agent_discovery_manifest_failure(self, mock_tool_class):
        """Test standalone discovery function with failure."""
        # Setup mock
        mock_tool = Mock()
        mock_tool.get_discovery_manifest.return_value = ToolResult(
            output=None,
            success=False,
            error="Discovery failed"
        )
        mock_tool_class.return_value = mock_tool
        
        # Execute and verify exception
        with pytest.raises(Exception, match="Discovery failed"):
            get_agent_discovery_manifest()


class TestToolInitialization:
    """Test tool initialization and dependencies."""
    
    def test_tool_initialization_default(self):
        """Test tool initialization with default parameters."""
        tool = SwarmScoreTool()
        assert "api.swarmsync.ai" in tool.api_base_url
        assert not tool.api_base_url.endswith('/')
    
    def test_tool_initialization_custom_url(self):
        """Test tool initialization with custom URL."""
        custom_url = "https://custom.api.com/v1/swarmscore/"
        tool = SwarmScoreTool(api_base_url=custom_url)
        assert tool.api_base_url == "https://custom.api.com/v1/swarmscore"
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests', None)
    def test_tool_initialization_missing_requests(self):
        """Test tool initialization without requests library."""
        with pytest.raises(ImportError, match="requests is required"):
            SwarmScoreTool()


class TestIntegrationScenarios:
    """Test realistic integration scenarios."""
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_full_workflow_success(self, mock_requests):
        """Test complete workflow: load -> verify -> discover."""
        tool = SwarmScoreTool()
        
        # Setup mock responses
        load_data = {
            "score": 90,
            "tier": "platinum",
            "verify_payload": {"signature": "test123"}
        }
        verify_data = {"verified": True}
        manifest_data = {"agents": ["agent1"]}
        
        mock_responses = [
            Mock(json=lambda: load_data, raise_for_status=lambda: None),
            Mock(json=lambda: verify_data, raise_for_status=lambda: None),
            Mock(json=lambda: manifest_data, raise_for_status=lambda: None)
        ]
        
        # Configure mock to return different responses for different calls
        mock_requests.exceptions = real_requests.exceptions
        mock_requests.get.side_effect = [mock_responses[0], mock_responses[2]]
        mock_requests.post.return_value = mock_responses[1]
        
        # Execute workflow
        load_result = tool.load_swarmscore("test-agent")
        assert load_result.success is True
        assert load_result.output["score"] == 90
        
        verify_result = tool.verify_swarmscore(load_data["verify_payload"])
        assert verify_result.success is True
        assert verify_result.output["verified"] is True
        
        manifest_result = tool.get_discovery_manifest()
        assert manifest_result.success is True
        assert "agent1" in manifest_result.output["agents"]
    
    @patch('praisonai_tools.tools.swarmscore_tool.requests')
    def test_error_recovery(self, mock_requests):
        """Test graceful error handling and recovery."""
        tool = SwarmScoreTool()
        
        # First call fails, second succeeds
        mock_requests.exceptions = real_requests.exceptions
        mock_requests.get.side_effect = [
            real_requests.exceptions.RequestException("Network timeout"),
            Mock(
                json=lambda: {"score": 80}, 
                raise_for_status=lambda: None
            )
        ]
        
        # First attempt fails
        result1 = tool.load_swarmscore("test-agent")
        assert result1.success is False
        assert result1.error == "Failed to load SwarmScore: RequestException"
        
        # Second attempt succeeds
        result2 = tool.load_swarmscore("test-agent")
        assert result2.success is True
        assert result2.output["score"] == 80