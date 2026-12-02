"""Tests for the context dome manager (CHM).
"""
import pytest

from melian.core.chm import (
    CHM,
    Dome,
    DomeOverflowError,
    SkillSpec,
)


def make_skill(name: str, body: str = "instrucciones", maturity: str = "verified") -> SkillSpec:
    return SkillSpec(name=name, description=f"skill {name}", body=body, maturity=maturity)


class TestSkillSpec:
    def test_maturity_required_and_valid(self):
        with pytest.raises(ValueError, match="maturity"):
            SkillSpec(name="x", description="d", body="b", maturity="magica")

    def test_skill_size_is_measured(self):
        s = make_skill("grande", body="x" * 500)
        assert s.size_chars() > 500


class TestDome:
    def test_the_dome_declares_its_limit(self):
        d = Dome(name="proyecto-a", max_context_chars=1000)
        assert d.max_context_chars == 1000

    def test_overflow_is_an_explicit_error_with_a_breakdown(self):
        """HA-1: never truncate silently; the error says what to consolidate."""
        d = Dome(name="a", max_context_chars=100)
        d.add_skill(make_skill("s1", body="x" * 60))
        d.add_skill(make_skill("s2", body="x" * 60))
        with pytest.raises(DomeOverflowError) as exc:
            d.validate_size()
        # the breakdown names the sources and their sizes
        msg = str(exc.value)
        assert "s1" in msg and "s2" in msg

    def test_within_the_limit_validates(self):
        d = Dome(name="a", max_context_chars=1000)
        d.add_skill(make_skill("s1", body="x" * 60))
        d.validate_size()  # no lanza

    def test_registered_write(self):
        """HA-2: writes go through the API and leave a record."""
        d = Dome(name="a", max_context_chars=1000)
        d.add_skill(make_skill("s1"), writer="agente-1")
        d.add_skill(make_skill("s2"), writer="agente-2")
        assert d.last_writer == "agente-2"


class TestHierarchicalPrecedence:
    """OC-3: the source closest to the scope wins."""

    def _chm(self) -> CHM:
        chm = CHM()
        chm.register_global(Dome(name="global", max_context_chars=5000))
        chm.register_project(
            "proyecto-a",
            Dome(name="proyecto-a", max_context_chars=3000),
        )
        chm.register_repo(
            "proyecto-a", "repo-1",
            Dome(name="repo-1", max_context_chars=2000),
        )
        return chm

    def test_global_skill_visible_in_repo_scope(self):
        chm = self._chm()
        chm.get_global().add_skill(make_skill("convenciones", body="global"))
        payload = chm.resolve(("proyecto-a", "repo-1"))
        assert "convenciones" in payload.skills

    def test_repo_beats_project_and_global(self):
        chm = self._chm()
        chm.get_global().add_skill(make_skill("estilo", body="global"))
        chm.get_project("proyecto-a").add_skill(make_skill("estilo", body="proyecto"))
        chm.get_repo("proyecto-a", "repo-1").add_skill(make_skill("estilo", body="repo"))
        payload = chm.resolve(("proyecto-a", "repo-1"))
        assert payload.skills["estilo"].body == "repo"

    def test_project_scope_does_not_see_repo_skills(self):
        """Isolation: the lower level does not pollute the upper one."""
        chm = self._chm()
        chm.get_repo("proyecto-a", "repo-1").add_skill(make_skill("solo-repo"))
        payload = chm.resolve(("proyecto-a",))
        assert "solo-repo" not in payload.skills

    def test_two_isolated_projects(self):
        """R5: cross-contamination impossible."""
        chm = self._chm()
        chm.register_project("proyecto-b", Dome(name="proyecto-b", max_context_chars=3000))
        chm.get_project("proyecto-a").add_skill(make_skill("privado-a"))
        payload = chm.resolve(("proyecto-b",))
        assert "privado-a" not in payload.skills


class TestResolution:
    def test_payload_validates_the_total_limit(self):
        chm = CHM()
        chm.register_project("p", Dome(name="p", max_context_chars=50))
        chm.get_project("p").add_skill(make_skill("s", body="x" * 100))
        with pytest.raises(DomeOverflowError):
            chm.resolve(("p",))

    def test_empty_scope_returns_global_only(self):
        chm = CHM()
        chm.register_global(Dome(name="global", max_context_chars=5000))
        chm.get_global().add_skill(make_skill("base"))
        payload = chm.resolve(())
        assert list(payload.skills) == ["base"]

    def test_unknown_scope_is_an_error(self):
        chm = CHM()
        with pytest.raises(KeyError):
            chm.resolve(("no-existe",))
