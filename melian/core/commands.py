"""Syntax-aware command permissions.

.. note::
   Component of **Melian**. Syntax-Aware Command Permissioning
   from the corpus (OpenCode tree-sitter, Hermes deobfuscated
   matching, arXiv 2609.00006): evaluate grants over the
   command's STRUCTURE, not by string prefix.

Why
---
``"git push".startswith("git")`` is a literal coincidence:
`git  push` (double space), `git push --force`, or a chained
`; rm` evade it. The parser separates program/arguments,
pipes and operators; the matcher decides over that structure —
fail-closed: without a rule that allows it, nothing passes.
"""
from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class ParsedCommand:
    """A command parsed into an evaluable structure."""

    program: str
    args: tuple = ()
    #: programs that appear after a pipe or list operator
    pipe_programs: tuple = ()
    #: ; | & && || newline $( ) ` <( >( is present (expansion/chaining)
    has_shell_operators: bool = False
    #: $( ) ` <( >( — runs a program the parser cannot see
    has_substitution: bool = False
    #: < or > — reads or writes files outside the grant
    has_redirection: bool = False

    @property
    def subcommand(self) -> str:
        return self.args[0] if self.args else ""

    @property
    def program_args(self) -> tuple:
        return (self.program, *self.args)


#: operators that break the command's unity
_OPS = (";", "|", "&", "\n", "\r", "$(", "`", "<(", ">(")
#: constructs that execute a program hidden inside an argument
_SUBSTITUTIONS = ("$(", "`", "<(", ">(")
#: file redirections
_REDIRECTIONS = ("<", ">")


def parse_command(texto: str) -> ParsedCommand:
    """Parses a shell command into structure (stdlib: shlex + split)."""
    texto = texto.strip()
    has_ops = any(op in texto for op in _OPS)
    has_subst = any(op in texto for op in _SUBSTITUTIONS)
    has_redir = any(op in texto for op in _REDIRECTIONS)
    # a newline is a command separator, exactly like ';'
    texto = texto.replace("\r\n", ";").replace("\n", ";") \
                 .replace("\r", ";")
    # split on operators to discover ALL programs ('&&' before the
    # lone background '&', which also starts a new command)
    segmentos = [texto]
    for op in (";", "&&", "||", "&"):
        siguiente = []
        for seg in segmentos:
            siguiente.extend(seg.split(op))
        segmentos = siguiente
    # each segment may contain pipes
    programas_por_segmento = []
    for seg in segmentos:
        partes = [p.strip() for p in seg.split("|") if p.strip()]
        programas = []
        for p in partes:
            try:
                toks = shlex.split(p)
            except ValueError:
                toks = p.split()
            # drop $(...) `...` expansions — the inner program is
            # treated as an operator: has_shell_operators is already set
            if toks:
                programas.append(toks[0])
        programas_por_segmento.append(programas)
    # the main command: first program of the first segment
    try:
        toks = shlex.split(segmentos[0].split("|")[0])
    except ValueError:
        toks = segmentos[0].split("|")[0].split()
    program = toks[0] if toks else ""
    args = tuple(toks[1:])
    # pipes: all programs except the main one
    pipes = []
    for programas in programas_por_segmento:
        for i, prog in enumerate(programas):
            if not (i == 0 and programas is programas_por_segmento[0]
                    and prog == program):
                if prog not in pipes:
                    pipes.append(prog)
    return ParsedCommand(program=program, args=args,
                         pipe_programs=tuple(pipes),
                         has_shell_operators=has_ops,
                         has_substitution=has_subst,
                         has_redirection=has_redir)


class CommandMatcher:
    """Evaluates permissions over the command's STRUCTURE.

    Rules ``(program, *subargs)``: if subargs are given, the rule
    only allows/denies that STRUCTURAL prefix (program +
    subcommand); without subargs, it applies to the whole program.
    Priority: specific deny > specific allow; for the same
    program, the rule with subargs is more specific.
    """

    def __init__(self, default_allow: bool = False):
        self._allow: list = []   # (program, sub) tuples
        self._deny: list = []
        self._default_allow = default_allow

    def allow(self, program: str, *subargs: str) -> None:
        self._allow.append((program, subargs))

    def deny(self, program: str, *subargs: str) -> None:
        self._deny.append((program, subargs))

    def _rule_covers(self, regla, parsed: ParsedCommand,
                     extra_program: str = None) -> bool:
        """Does the rule apply to the program (main or piped)?"""
        programas = [parsed.program, *parsed.pipe_programs]
        if extra_program:
            programas.append(extra_program)
        prog, sub = regla
        for p in programas:
            if p != prog:
                continue
            if not sub:
                return True   # whole-program rule
            # rule with sub: the command must start with sub
            if tuple(parsed.args[:len(sub)]) == tuple(sub):
                return True
        return False

    def _denied_specific(self, parsed: ParsedCommand) -> bool:
        """deny with subargs beats whole-program allow."""
        for prog, sub in self._deny:
            if sub and prog == parsed.program and \
                    tuple(parsed.args[:len(sub)]) == tuple(sub):
                return True
        return False

    def allowed(self, texto: str) -> bool:
        """Does this command pass the rules? (fail-closed)."""
        try:
            parsed = parse_command(texto)
        except Exception:   # noqa: BLE001 — unparsable: nothing passes
            return self._default_allow and False
        # a substitution runs a program the structure cannot see:
        # under default deny it never passes, and with deny rules
        # we cannot prove the hidden program is not denied
        if parsed.has_substitution and \
                (not self._default_allow or self._deny):
            return False
        # a redirection reads/writes files no grant covers
        if parsed.has_redirection and not self._default_allow:
            return False
        # a specific deny always wins
        for prog, sub in self._deny:
            if sub and prog == parsed.program and \
                    tuple(parsed.args[:len(sub)]) == tuple(sub):
                return False
        # pipes and chained commands: ALL programs must pass
        for regla_neg in self._deny:
            prog, sub = regla_neg
            for p in (parsed.program, *parsed.pipe_programs):
                if p == prog:
                    if not sub:
                        return False   # whole-program deny
                    if tuple(parsed.args[:len(sub)]) == tuple(sub):
                        return False
        if self._default_allow:
            return True
        # default deny: every program needs a rule that covers
        # it (whole program OR a matching program+sub)
        programas = [(parsed.program, parsed.args)]
        for p in parsed.pipe_programs:
            programas.append((p, ()))
        for prog, args in programas:
            cubierto = False
            for regla_prog, regla_sub in self._allow:
                if regla_prog != prog:
                    continue
                if not regla_sub:
                    cubierto = True   # whole program
                    break
                if tuple(args[:len(regla_sub)]) == tuple(regla_sub):
                    cubierto = True
                    break
            if not cubierto:
                return False
        return True


def too_permissive(matcher: CommandMatcher) -> bool:
    """Heuristic: whole-program grants for binaries that are
    'dangerous per se' (git, rm, curl, npm, pip...) are a
    firehose — warn."""
    peligrosos = {"git", "rm", "curl", "wget", "npm", "pip",
                  "sudo", "chmod", "chown", "dd", "sh", "bash"}
    for prog, sub in matcher._allow:
        if prog in peligrosos and not sub:
            return True
    return False
