"""Tests for syntax-aware command permissioning.

Syntax-Aware Command Permissioning from the corpus (OpenCode/Hermes,
arXiv 2609.00006): grants are evaluated over the PARSED structure
of the command (program + arguments), not by string-prefix matching
— trivial variations (`git push --force`, GIT Push, subshell) do not
evade the deny.
"""
import pytest

from melian.core.commands import (
    CommandMatcher,
    parse_command,
    too_permissive,
)


class TestParser:
    def test_parses_program_and_args(self):
        c = parse_command("git push --force origin main")
        assert c.program == "git"
        assert c.args == ("push", "--force", "origin", "main")
        assert c.subcommand == "push"

    def test_splits_on_spaces_and_quotes(self):
        c = parse_command('git commit -m "mensaje con espacios"')
        assert c.args == ("commit", "-m", "mensaje con espacios")

    def test_detects_dangerous_operators(self):
        c = parse_command("echo hola; rm -rf /")
        assert c.has_shell_operators is True
        assert "rm" in c.pipe_programs

    def test_pipe_extracts_the_programs(self):
        c = parse_command("cat x | grep y | wc -l")
        assert c.pipe_programs == ("grep", "wc")

    def test_subshell_y_backticks(self):
        c = parse_command("echo $(whoami) `id`")
        assert c.has_shell_operators is True
        assert c.pipe_programs == ()   # expansion, no pipe


class TestMatcher:
    def test_structural_deny_not_evaded_by_variations(self):
        """The finding's case: deny `git push` must catch
        `git push --force`, `git  push`, `git push origin` — but
        NOT `git push --dry-run` if allowed... here: simple
        structural deny."""
        m = CommandMatcher()
        m.deny("git", "push")
        for variante in ["git push", "git push --force",
                         "git  push origin main", "git push -u"]:
            assert not m.allowed(variante), variante

    def test_whole_program_allow(self):
        """Allow pytest: any use of pytest passes; the
        rest falls to the default deny."""
        m = CommandMatcher(default_allow=False)
        m.allow("pytest")
        assert m.allowed("pytest tests/ -q")
        assert not m.allowed("rm -rf /")

    def test_allow_with_args_is_bounded(self):
        """Allow git add (only add): git push does NOT pass."""
        m = CommandMatcher(default_allow=False)
        m.allow("git", "add")
        assert m.allowed("git add -A")
        assert not m.allowed("git push")
        assert not m.allowed("git commit")

    def test_deny_beats_allow(self):
        m = CommandMatcher(default_allow=True)
        m.allow("git")
        m.deny("git", "push")
        assert m.allowed("git status")
        assert not m.allowed("git push origin")

    def test_shell_operators_almost_always_deny(self):
        """`echo hola; rm -rf /`: the echo may be allowed,
        but the operator introduces rm — it does not pass without an allow for rm."""
        m = CommandMatcher(default_allow=True)
        m.deny("rm")
        assert not m.allowed("echo hola; rm -rf /")
        # no explicit deny of rm but with default_allow=False:
        m2 = CommandMatcher(default_allow=False)
        m2.allow("echo")
        assert not m2.allowed("echo hola; rm -rf /")

    def test_pipe_requires_all_allowed(self):
        m = CommandMatcher(default_allow=False)
        m.allow("cat")
        m.allow("grep")
        assert m.allowed("cat x | grep y")
        m.deny("grep")
        assert not m.allowed("cat x | grep y")

    def test_too_permissive_detects_dangerous_grants(self):
        """The firehose: `allow git` with no args permits push/push
        --force — the matcher warns that it is too broad."""
        m = CommandMatcher(default_allow=False)
        m.allow("git")
        assert too_permissive(m) is True
        m2 = CommandMatcher(default_allow=False)
        m2.allow("git", "status")
        assert too_permissive(m2) is False

    def test_default_is_deny(self):
        """Fail-closed by construction: a matcher with no rules
        lets nothing through."""
        assert not CommandMatcher().allowed("rm -rf /")
        assert not CommandMatcher().allowed("pytest")

    @pytest.mark.parametrize("evasion", [
        "pytest $(rm -rf x)",        # command substitution
        "pytest `whoami`",           # backticks
        "pytest <(rm -rf x)",        # process substitution
        "pytest & rm -rf x",         # background + new command
        "pytest\nrm -rf x",          # newline is a separator
        "pytest\r\nrm -rf x",
        "pytest > ~/.bashrc",        # write outside the grant
        "pytest < /etc/passwd",      # read outside the grant
    ])
    def test_allowed_program_cannot_smuggle_another(self, evasion):
        """An allowed program must not carry a hidden one: the
        parser flags the construct and default deny rejects it."""
        m = CommandMatcher(default_allow=False)
        m.allow("pytest")
        assert m.allowed("pytest tests/ -q")
        assert not m.allowed(evasion), evasion

    def test_substitution_cannot_hide_a_denied_program(self):
        """default_allow + deny rm: rm inside $( ) is still denied."""
        m = CommandMatcher(default_allow=True)
        m.deny("rm")
        assert not m.allowed("echo $(rm -rf /)")
        assert not m.allowed("echo `rm -rf /`")
        assert m.allowed("echo hola")

    def test_newline_and_background_expose_the_second_program(self):
        c = parse_command("pytest & rm -rf x")
        assert "rm" in c.pipe_programs
        c = parse_command("pytest\nrm -rf x")
        assert "rm" in c.pipe_programs

    def test_harness_real_case(self):
        """allowed_commands=('pytest',) from the contract: pytest passes,
        git push does NOT (structural, not string-prefix)."""
        m = CommandMatcher(default_allow=False)
        for cmd in ["pytest", "python -m pytest tests/ -q"]:
            m.allow(*parse_command(cmd).program_args[:1]
                    if " " not in cmd else [cmd.split()[0]])
        m.allow("pytest")
        m.allow("python", "-m", "pytest")
        assert m.allowed("pytest tests/ -q")
        assert m.allowed("python -m pytest tests/core -q")
        assert not m.allowed("git push")
