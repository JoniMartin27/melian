"""CLI agent adapters: the IAgentProvider family."""
from .base import AgentCapabilities, AgentRunResult, AgentTask, IAgentProvider
from .claude import ClaudeCodeProvider
from .codex import CodexProvider
from .copilot import CopilotProvider
from .opencode import OpenCodeProvider

__all__ = [
    "AgentCapabilities",
    "AgentRunResult",
    "AgentTask",
    "IAgentProvider",
    "ClaudeCodeProvider",
    "CodexProvider",
    "CopilotProvider",
    "OpenCodeProvider",
]
