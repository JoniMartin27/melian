"""Contextual Hierarchy Manager (CHM).

Manages multiple projects x repositories x context domes without
cross-contamination. See ADR-0002 for the full decision.

Distilled ideas:
- From the Engram project: the agent consults the dome before
  asking the human.
- bounding with an explicit error — never silently
  truncated; the breakdown shows what to consolidate.
- one writer per state, registered.
- SKILL.md skills (agentskills.io)
  with hierarchical precedence; verified maturity.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

#: Admitted maturities for a criterion source (SkillEvaluator).
VALID_MATURITIES = ("verified", "unverified")


class DomeOverflowError(Exception):
    """Dome overflow: explicit error with a breakdown.

    The message names each source and its size so that
    consolidating (merging, summarizing, pruning) is mechanical,
    not guesswork.
    """


@dataclass(frozen=True)
class SkillSpec:
    """Criterion source in skill format (agentskills.io)."""
    name: str
    description: str
    body: str
    maturity: str = "unverified"

    def __post_init__(self):
        if self.maturity not in VALID_MATURITIES:
            raise ValueError(
                f"maturity={self.maturity!r} invalid; use one of {VALID_MATURITIES}"
            )

    def size_chars(self) -> int:
        return len(self.body) + len(self.description) + len(self.name)


@dataclass
class Dome:
    """A context dome: a bounded knowledge container.

    The limit is contractual (`max_context_chars`): exceeding it
    is an error, not a truncation.
    """
    name: str
    max_context_chars: int
    skills: dict = field(default_factory=dict)
    documents: dict = field(default_factory=dict)  # name -> content
    last_writer: Optional[str] = None

    def add_skill(self, skill: SkillSpec, writer: str = "unknown") -> None:
        """Sole write path for skills; records who writes."""
        self.skills[skill.name] = skill
        self.last_writer = writer

    def add_document(self, name: str, content: str, writer: str = "unknown") -> None:
        self.documents[name] = content
        self.last_writer = writer

    def used_chars(self) -> int:
        return sum(s.size_chars() for s in self.skills.values()) + sum(
            len(c) for c in self.documents.values()
        )

    def validate_size(self) -> None:
        if self.used_chars() > self.max_context_chars:
            desglose = []
            for s in self.skills.values():
                desglose.append(f"skill {s.name}: {s.size_chars()}")
            for name, content in self.documents.items():
                desglose.append(f"doc {name}: {len(content)}")
            raise DomeOverflowError(
                f"dome '{self.name}' exceeds its limit "
                f"({self.used_chars()}/{self.max_context_chars} chars). "
                f"Consolidate before continuing — breakdown: "
                f"{'; '.join(desglose)}"
            )


@dataclass(frozen=True)
class ContextPayload:
    """Resolved injectable context for a specific scope."""
    scope: tuple
    skills: dict          # name -> SkillSpec (resolved by precedence)


class CHM:
    """Global -> Project -> Repo -> Dome hierarchy.

    Scope-based resolution assembles the applicable context:
    global always; project and repo only if the scope includes
    them; and skills with the same name are resolved by the level
    CLOSEST to the scope.
    """

    def __init__(self) -> None:
        self._global: Optional[Dome] = None
        self._projects: dict[str, Dome] = {}
        self._repos: dict[tuple[str, str], Dome] = {}

    # -- registration -----------------------------------------------------
    def register_global(self, dome: Dome) -> None:
        self._global = dome

    def register_project(self, project: str, dome: Dome) -> None:
        self._projects[project] = dome

    def register_repo(self, project: str, repo: str, dome: Dome) -> None:
        self._repos[(project, repo)] = dome

    # -- access -------------------------------------------------------
    def get_global(self) -> Dome:
        if self._global is None:
            raise KeyError("no global dome registered")
        return self._global

    def get_project(self, project: str) -> Dome:
        return self._projects[project]

    def get_repo(self, project: str, repo: str) -> Dome:
        return self._repos[(project, repo)]

    # -- resolution ---------------------------------------------------
    def resolve(self, scope: tuple) -> ContextPayload:
        """Assembles the context for a scope (project, repo, ...).

        Only the levels included in the scope contribute knowledge;
        the closest level wins on name collisions.
        """
        merged: dict[str, SkillSpec] = {}
        # precedence order: global (base) -> project -> repo
        levels: list[Dome] = []
        if self._global is not None:
            levels.append(self._global)
        if scope:
            project = scope[0]
            if project not in self._projects:
                raise KeyError(f"project '{project}' not registered")
            levels.append(self._projects[project])
        if len(scope) >= 2:
            repo_key = (scope[0], scope[1])
            if repo_key not in self._repos:
                raise KeyError(f"repo '{repo_key}' not registered")
            levels.append(self._repos[repo_key])

        for dome in levels:
            merged.update(dome.skills)

        # the most specific dome validates its own size
        for dome in levels:
            dome.validate_size()

        return ContextPayload(scope=scope, skills=merged)
