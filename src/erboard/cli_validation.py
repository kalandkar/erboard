from __future__ import annotations

import difflib
import os
import re
import shlex
import shutil
import sys
from collections.abc import Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from typer import _click as _click_mod
from typer.core import TyperCommand, TyperGroup

from erboard.agents.defaults import create_default_agent_registry
from erboard.completion import get_model_thinking_info
from erboard.llm.config import (
    ALLOWED_THINKING_LEVELS,
    LLMConfig,
    LLMProviderName,
    normalize_thinking_level,
)
from erboard.llm.errors import LLMConfigurationError
from erboard.llm.settings import get_provider_model
from erboard.policy.models import FailureThreshold
from erboard.reporting.models import OutputFormat
from erboard.review.agent_config import AgentConfig, AgentConfigLoader
from erboard.review.config import (
    _NON_OPENROUTER_ZDR_ERROR,
    ReviewConfig,
    _free_model_zdr_error,
    is_free_openrouter_model,
    resolve_review_config,
)
from erboard.review.profiles import ReviewProfile
from erboard.review.skip import parse_skip_agents

_SENSITIVE_VALUE_FLAGS: frozenset[str] = frozenset(
    {
        "--api-key",
        "-k",
        "--token",
        "--password",
        "--secret",
    }
)

_SENSITIVE_PREFIXES: tuple[str, ...] = (
    "AQ.",
    "AIza",
    "sk-or-",
    "sk-",
)

_NO_SUCH_COMMAND_RE = re.compile(r"No such command ['\"]([^'\"]+)['\"]")
_INVALID_CHOICE_RE = re.compile(r"['\"]([^'\"]+)['\"] is not one of")
_NEGATIVE_NUMBER_RE = re.compile(r"^-(?:\d+(?:\.\d*)?|\.\d+)$")

_UNQUOTED_PLACEHOLDERS: frozenset[str] = frozenset(
    {
        "<repo-path>",
        "<profile>",
        "<level>",
        "<REDACTED>",
    }
)

_ACTIVE_RAW_ARGS: ContextVar[tuple[str, list[str]] | None] = ContextVar(
    "erboard_active_raw_args",
    default=None,
)
_ACTIVE_STANDALONE_MODE: ContextVar[bool] = ContextVar(
    "erboard_active_standalone_mode",
    default=True,
)


@dataclass(frozen=True)
class ValidationIssue:
    """Single locally detected CLI validation issue."""

    message: str
    hint: str | None = None
    suggestion: str | None = None
    kind: str = "validation"


@dataclass(frozen=True)
class CommandReplacement:
    """A safe token substitution for reconstructing a suggested CLI command."""

    option: str
    old_value: str
    new_value: str
    is_option_name: bool = False
    is_comma_item: bool = False
    is_command: bool = False
    is_positional: bool = False
    remove_token: bool = False
    existing_option: str | None = None
    is_placeholder: bool = False


@dataclass(frozen=True)
class ReviewPreflightResult:
    """Aggregated offline pre-flight validation result for `erboard review`."""

    issues: list[ValidationIssue] = field(default_factory=list)
    review_config: ReviewConfig | None = None
    llm_config: LLMConfig | None = None
    parsed_skip: list[str] = field(default_factory=list)
    loaded_agent_config: AgentConfig | None = None
    replacements: list[CommandReplacement] = field(default_factory=list)
    vertex_unconfigured_message: str | None = None

    @property
    def ok(self) -> bool:
        return not self.issues


def _is_sensitive_flag(token: str) -> bool:
    name = token.split("=", 1)[0]
    return name in _SENSITIVE_VALUE_FLAGS


def _looks_like_secret(value: str) -> bool:
    return any(value.startswith(prefix) for prefix in _SENSITIVE_PREFIXES)


def redact_sensitive_args(args: Sequence[str]) -> list[str]:
    """Return a copy of argv tokens with secret flag values replaced by <REDACTED>."""
    redacted: list[str] = []
    redact_next = False
    for token in args:
        if redact_next:
            redacted.append("<REDACTED>")
            redact_next = False
            continue
        if token == "--":
            redacted.append(token)
            continue
        if "=" in token:
            opt, val = token.split("=", 1)
            if opt in _SENSITIVE_VALUE_FLAGS or _looks_like_secret(val):
                redacted.append(f"{opt}=<REDACTED>")
                continue
        if _is_sensitive_flag(token):
            redacted.append(token)
            redact_next = True
            continue
        redacted.append(token)
    return redacted


def _apply_comma_item_replacement(raw_value: str, old_item: str, new_item: str) -> str:
    parts = raw_value.split(",")
    updated: list[str] = []
    replaced = False
    for part in parts:
        if not replaced and part.strip() == old_item:
            leading = part[: len(part) - len(part.lstrip())]
            trailing = part[len(part.rstrip()) :]
            updated.append(f"{leading}{new_item}{trailing}")
            replaced = True
        else:
            updated.append(part)
    return ",".join(updated)


@dataclass
class _ArgItem:
    """Single parsed CLI token or option/value pair for reconstruction."""

    kind: str  # "positional" | "option" | "unknown" | "passthrough"
    raw_tokens: list[str]
    opt_name: str | None = None
    param_name: str | None = None
    param: Any = None
    has_value: bool = False
    attached_value: str | None = None
    is_multiple: bool = False
    is_flag: bool = False
    keep: bool = True


@dataclass(frozen=True)
class OptionCleanupResult:
    """Result of single-pass unknown-option cleanup and non-repeatable deduplication."""

    suggested_command: str | None
    removed_unknowns: list[str] = field(default_factory=list)
    replaced_unknowns: list[tuple[str, str]] = field(default_factory=list)
    deduped_options: list[str] = field(default_factory=list)
    primary_existing_option: str | None = None


def _is_option_like(token: str) -> bool:
    """Return True if token looks like a CLI flag (not '-', '--', or negative number)."""
    return (
        token.startswith("-") and token not in ("-", "--") and not _NEGATIVE_NUMBER_RE.match(token)
    )


def _option_takes_value(param: Any) -> bool:
    """Return True if a Click/Typer option parameter consumes a value argument."""
    if getattr(param, "is_flag", False) or getattr(param, "count", False):
        return False
    return getattr(param, "nargs", 1) > 0


def _dedupe_preserve_order(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def cleanup_command_options(
    prog_name: str,
    raw_args: Sequence[str],
    opt_map: dict[str, Any],
    *,
    primary_bad_opt: str | None = None,
) -> OptionCleanupResult:
    """Clean all unknown/mistyped options and deduplicate non-repeatable options (last-wins)."""
    if not raw_args:
        return OptionCleanupResult(suggested_command=None)

    tokens = redact_sensitive_args(raw_args)
    items: list[_ArgItem] = []

    # Pass 1: Tokenize respecting `--`, option value-taking metadata, and flag guards
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            items.append(_ArgItem(kind="passthrough", raw_tokens=tokens[i:]))
            break
        if not _is_option_like(tok):
            items.append(_ArgItem(kind="positional", raw_tokens=[tok]))
            i += 1
            continue

        if tok.startswith("--") and "=" in tok:
            opt_name, eq_val = tok.split("=", 1)
        else:
            opt_name, eq_val = tok, None

        if opt_name in opt_map:
            param = opt_map[opt_name]
            param_name = getattr(param, "name", None) or opt_name
            takes_val = _option_takes_value(param)
            is_multiple = bool(getattr(param, "multiple", False))
            if eq_val is not None:
                items.append(
                    _ArgItem(
                        kind="option",
                        raw_tokens=[tok],
                        opt_name=opt_name,
                        param_name=param_name,
                        param=param,
                        has_value=True,
                        attached_value=eq_val,
                        is_multiple=is_multiple,
                        is_flag=not takes_val,
                    )
                )
                i += 1
            elif (
                takes_val
                and i + 1 < len(tokens)
                and tokens[i + 1] != "--"
                and not _is_option_like(tokens[i + 1])
            ):
                items.append(
                    _ArgItem(
                        kind="option",
                        raw_tokens=[tok, tokens[i + 1]],
                        opt_name=opt_name,
                        param_name=param_name,
                        param=param,
                        has_value=True,
                        attached_value=tokens[i + 1],
                        is_multiple=is_multiple,
                        is_flag=False,
                    )
                )
                i += 2
            else:
                items.append(
                    _ArgItem(
                        kind="option",
                        raw_tokens=[tok],
                        opt_name=opt_name,
                        param_name=param_name,
                        param=param,
                        has_value=False,
                        attached_value=None,
                        is_multiple=is_multiple,
                        is_flag=not takes_val,
                    )
                )
                i += 1
        else:
            items.append(
                _ArgItem(
                    kind="unknown",
                    raw_tokens=[tok],
                    opt_name=opt_name,
                    has_value=eq_val is not None,
                    attached_value=eq_val,
                )
            )
            i += 1

    # Pass 2: Resolve every unknown option against valid/substituted options
    valid_param_items: dict[str, list[_ArgItem]] = {}
    for item in items:
        if item.kind == "option" and item.param_name:
            valid_param_items.setdefault(item.param_name, []).append(item)

    long_opts = [o for o in opt_map if o.startswith("--")]
    all_opts = list(opt_map.keys())
    substituted_param_names: set[str] = set()
    carryover_values: dict[str, str] = {}
    removed_unknowns: list[str] = []
    replaced_unknowns: list[tuple[str, str]] = []
    primary_existing_option: str | None = None
    changed = False

    for item in items:
        if item.kind != "unknown":
            continue
        bad_opt = item.opt_name or item.raw_tokens[0]
        candidates = (long_opts if bad_opt.startswith("--") else all_opts) or all_opts
        matches = difflib.get_close_matches(bad_opt, candidates, n=3, cutoff=0.6)
        if not matches:
            item.keep = False
            removed_unknowns.append(bad_opt)
            changed = True
            continue

        best_opt = matches[0]
        best_param = opt_map[best_opt]
        best_name = getattr(best_param, "name", None) or best_opt
        is_multiple = bool(getattr(best_param, "multiple", False))
        existing_valid = valid_param_items.get(best_name, [])

        if not is_multiple and (existing_valid or best_name in substituted_param_names):
            item.keep = False
            removed_unknowns.append(bad_opt)
            changed = True
            if bad_opt == primary_bad_opt and existing_valid and primary_existing_option is None:
                primary_existing_option = existing_valid[-1].opt_name
            if item.attached_value is not None:
                carryover_values[best_name] = item.attached_value
            continue

        takes_val = _option_takes_value(best_param)
        if item.attached_value is not None:
            item.raw_tokens = [f"{best_opt}={item.attached_value}"]
        else:
            item.raw_tokens = [best_opt]
        item.kind = "option"
        item.opt_name = best_opt
        item.param_name = best_name
        item.param = best_param
        item.is_multiple = is_multiple
        item.is_flag = not takes_val
        substituted_param_names.add(best_name)
        replaced_unknowns.append((bad_opt, best_opt))
        changed = True

    # Pass 3: Deduplicate repeated non-repeatable options (last-wins; prefer last with value)
    grouped_options: dict[str, list[_ArgItem]] = {}
    for item in items:
        if item.keep and item.kind == "option" and not item.is_multiple and item.param_name:
            grouped_options.setdefault(item.param_name, []).append(item)

    deduped_options: list[str] = []
    for param_name, group in grouped_options.items():
        if len(group) > 1:
            with_value = [it for it in group if it.has_value]
            winner = with_value[-1] if with_value else group[-1]
            for it in group:
                if it is not winner:
                    it.keep = False
                    if it.opt_name:
                        deduped_options.append(it.opt_name)
                    changed = True
        else:
            winner = group[0]

        if not winner.has_value and param_name in carryover_values:
            winner.raw_tokens = [winner.raw_tokens[0], carryover_values[param_name]]
            winner.has_value = True
            changed = True

    if not changed:
        return OptionCleanupResult(suggested_command=None)

    rebuilt_tokens: list[str] = []
    for item in items:
        if item.keep:
            rebuilt_tokens.extend(item.raw_tokens)

    display_prog = Path(prog_name).name or "erboard"
    suggested_cmd = " ".join(_format_shell_token(tok) for tok in (display_prog, *rebuilt_tokens))
    return OptionCleanupResult(
        suggested_command=suggested_cmd,
        removed_unknowns=_dedupe_preserve_order(removed_unknowns),
        replaced_unknowns=replaced_unknowns,
        deduped_options=_dedupe_preserve_order(deduped_options),
        primary_existing_option=primary_existing_option,
    )


def _format_shell_token(token: str) -> str:
    """Quote a shell token while leaving internal <...> placeholders unquoted."""
    if token in _UNQUOTED_PLACEHOLDERS:
        return token
    if "=" in token:
        opt, val = token.split("=", 1)
        if val in _UNQUOTED_PLACEHOLDERS:
            return f"{shlex.quote(opt)}={val}"
        if "," in val and any(part in _UNQUOTED_PLACEHOLDERS for part in val.split(",")):
            formatted_parts = [
                part if part in _UNQUOTED_PLACEHOLDERS else shlex.quote(part)
                for part in val.split(",")
            ]
            return f"{shlex.quote(opt)}={','.join(formatted_parts)}"
    if "," in token and any(part in _UNQUOTED_PLACEHOLDERS for part in token.split(",")):
        formatted_parts = [
            part if part in _UNQUOTED_PLACEHOLDERS else shlex.quote(part)
            for part in token.split(",")
        ]
        return ",".join(formatted_parts)
    return shlex.quote(token)


def reconstruct_command(
    prog_name: str,
    raw_args: Sequence[str],
    replacements: Sequence[CommandReplacement],
) -> str | None:
    """Reconstruct a copy-pasteable shell command applying safe replacements."""
    if not replacements or not raw_args:
        return None
    if all(rep.is_placeholder for rep in replacements):
        return None

    tokens = redact_sensitive_args(raw_args)
    applied_any = False

    for rep in replacements:
        if rep.remove_token:
            for idx, tok in enumerate(tokens):
                if tok == "--":
                    break
                typo_val: str | None = None
                if tok == rep.old_value:
                    pass
                elif tok.startswith(f"{rep.old_value}="):
                    _, typo_val = tok.split("=", 1)
                else:
                    continue
                tokens.pop(idx)
                applied_any = True
                if typo_val is not None and rep.existing_option:
                    for ex_idx, ex_tok in enumerate(tokens):
                        if ex_tok == "--":
                            break
                        if ex_tok == rep.existing_option:
                            has_value = (
                                ex_idx + 1 < len(tokens)
                                and tokens[ex_idx + 1] != "--"
                                and not tokens[ex_idx + 1].startswith("-")
                            )
                            if not has_value:
                                tokens.insert(ex_idx + 1, typo_val)
                            break
                break
            continue

        if rep.is_command:
            for idx, tok in enumerate(tokens):
                if tok == rep.old_value:
                    tokens[idx] = rep.new_value
                    applied_any = True
                    break
            continue

        if rep.is_positional:
            start_idx = 0
            for idx, tok in enumerate(tokens):
                if tok == "review":
                    start_idx = idx + 1
                    break
            for idx in range(start_idx, len(tokens)):
                if tokens[idx] == "--":
                    continue
                if tokens[idx] == rep.old_value:
                    tokens[idx] = rep.new_value
                    applied_any = True
                    break
            continue

        if rep.is_option_name:
            for idx, tok in enumerate(tokens):
                if tok == rep.old_value:
                    tokens[idx] = rep.new_value
                    applied_any = True
                    break
                if tok.startswith(f"{rep.old_value}="):
                    _, val = tok.split("=", 1)
                    tokens[idx] = f"{rep.new_value}={val}"
                    applied_any = True
                    break
            continue

        # Value replacement for a specific option (--opt val or --opt=val)
        for idx, tok in enumerate(tokens):
            if tok == rep.option and idx + 1 < len(tokens):
                val = tokens[idx + 1]
                if rep.is_comma_item:
                    new_val = _apply_comma_item_replacement(val, rep.old_value, rep.new_value)
                    if new_val != val:
                        tokens[idx + 1] = new_val
                        applied_any = True
                        break
                elif val == rep.old_value:
                    tokens[idx + 1] = rep.new_value
                    applied_any = True
                    break
            elif tok.startswith(f"{rep.option}="):
                opt, val = tok.split("=", 1)
                if rep.is_comma_item:
                    new_val = _apply_comma_item_replacement(val, rep.old_value, rep.new_value)
                    if new_val != val:
                        tokens[idx] = f"{opt}={new_val}"
                        applied_any = True
                        break
                elif val == rep.old_value:
                    tokens[idx] = f"{opt}={rep.new_value}"
                    applied_any = True
                    break

    if not applied_any:
        return None

    display_prog = Path(prog_name).name or "erboard"
    return " ".join(_format_shell_token(tok) for tok in (display_prog, *tokens))


def _get_prog_and_args() -> tuple[str, list[str]]:
    active = _ACTIVE_RAW_ARGS.get()
    if active is not None:
        return active
    return "erboard", list(sys.argv[1:])


def _render_error_panel(
    *,
    title: str,
    issues: Sequence[ValidationIssue],
    suggested_command: str | None = None,
    stderr_console: Console | None = None,
) -> None:
    """Render a red Rich validation error panel strictly to stderr."""
    err_console = stderr_console if stderr_console is not None else Console(stderr=True)
    lines: list[str] = []

    if len(issues) == 1:
        issue = issues[0]
        lines.append(escape(issue.message))
        if issue.suggestion:
            lines.append(f"\n[bold]Did you mean:[/bold] {escape(issue.suggestion)}")
        if issue.hint:
            lines.append(f"[bold]How to fix:[/bold] {escape(issue.hint)}")
    else:
        lines.append(f"[bold]Found {len(issues)} validation errors:[/bold]")
        for idx, issue in enumerate(issues, start=1):
            lines.append(f"\n[bold red]{idx}.[/bold red] {escape(issue.message)}")
            if issue.suggestion:
                lines.append(f"   [bold]Did you mean:[/bold] {escape(issue.suggestion)}")
            if issue.hint:
                lines.append(f"   [bold]How to fix:[/bold] {escape(issue.hint)}")

    if suggested_command:
        lines.append(f"\n[bold]Suggested command:[/bold]\n  {escape(suggested_command)}")

    err_console.print(
        Panel(
            "\n".join(lines),
            title=f"[bold red]{escape(title)}[/bold red]",
            border_style="red",
        )
    )


def render_review_validation_errors(
    result: ReviewPreflightResult,
    *,
    prog_name: str | None = None,
    raw_args: Sequence[str] | None = None,
    stderr_console: Console | None = None,
) -> None:
    """Render aggregated `erboard review` pre-flight validation errors to stderr."""
    if result.ok:
        return

    err_console = stderr_console if stderr_console is not None else Console(stderr=True)

    # Preserve exact VertexConfigurationError panel when Vertex config is the sole issue
    if (
        len(result.issues) == 1
        and result.issues[0].kind == "vertex_unconfigured"
        and result.vertex_unconfigured_message
    ):
        err_console.print(
            Panel(
                escape(result.vertex_unconfigured_message),
                title="[bold red]Vertex AI Configuration Error[/bold red]",
                border_style="red",
            )
        )
        return

    active_prog, active_args = _get_prog_and_args()
    effective_prog = prog_name if prog_name is not None else active_prog
    effective_args = list(raw_args) if raw_args is not None else active_args

    suggested_cmd = reconstruct_command(effective_prog, effective_args, result.replacements)
    _render_error_panel(
        title="Command Validation Error",
        issues=result.issues,
        suggested_command=suggested_cmd,
        stderr_console=err_console,
    )


def _collect_visible_option_map(ctx: Any) -> dict[str, Any]:
    if ctx is None or getattr(ctx, "command", None) is None:
        return {}
    opt_map: dict[str, Any] = {}
    for param in getattr(ctx.command, "params", ()):
        if getattr(param, "hidden", False):
            continue
        if getattr(param, "param_type_name", None) != "option":
            continue
        for opt in (*getattr(param, "opts", ()), *getattr(param, "secondary_opts", ())):
            if opt not in opt_map:
                opt_map[opt] = param
    return opt_map


def _find_existing_option(raw_args: Sequence[str], param: Any) -> str | None:
    """Return an existing option flag in raw_args belonging to param, if present."""
    param_opts = {
        *getattr(param, "opts", ()),
        *getattr(param, "secondary_opts", ()),
    }
    for tok in raw_args:
        if tok == "--":
            break
        opt_name = tok.split("=", 1)[0] if tok.startswith("--") and "=" in tok else tok
        if opt_name in param_opts:
            return opt_name
    return None


def _collect_visible_commands(ctx: Any) -> list[str]:
    if ctx is None or getattr(ctx, "command", None) is None:
        return []
    cmd = ctx.command
    if not hasattr(cmd, "list_commands") or not hasattr(cmd, "get_command"):
        return []
    names: list[str] = []
    for name in cmd.list_commands(ctx):
        sub = cmd.get_command(ctx, name)
        if sub is not None and not getattr(sub, "hidden", False):
            names.append(name)
    return sorted(names)


def _format_parse_exception(
    exc: BaseException,
    prog_name: str,
    raw_args: Sequence[str],
) -> tuple[ValidationIssue, str | None]:
    """Convert a Click/Typer parse-time exception into an actionable ValidationIssue."""
    ctx = getattr(exc, "ctx", None)
    command_path = (
        ctx.command_path if ctx is not None and getattr(ctx, "command_path", None) else prog_name
    )

    if isinstance(exc, _click_mod.exceptions.NoSuchOption):
        bad_opt = exc.option_name
        opt_map = _collect_visible_option_map(ctx)
        visible_opts = list(opt_map.keys())
        # Prefer long options when matching a long flag typo
        candidates = (
            [o for o in visible_opts if o.startswith("--")]
            if bad_opt.startswith("--")
            else visible_opts
        ) or visible_opts
        matches = difflib.get_close_matches(bad_opt, candidates, n=3, cutoff=0.6)
        if not matches and getattr(exc, "possibilities", None):
            matches = [p for p in exc.possibilities if p in visible_opts][:3]
        suggestion = ", ".join(matches) if matches else None

        cleanup = cleanup_command_options(
            prog_name,
            raw_args,
            opt_map,
            primary_bad_opt=bad_opt,
        )
        suggested_cmd = cleanup.suggested_command

        hint_parts: list[str] = []
        if matches:
            top_match = matches[0]
            if cleanup.primary_existing_option is not None:
                hint_parts.append(
                    f"Remove '{bad_opt}' (you already passed '{cleanup.primary_existing_option}')"
                )
            else:
                hint_parts.append(f"Replace '{bad_opt}' with '{top_match}'")
        else:
            hint_parts.append(f"Remove unknown option '{bad_opt}'")

        extra_removed = [o for o in cleanup.removed_unknowns if o != bad_opt]
        if extra_removed:
            hint_parts.append(f"also remove unknown option(s): {', '.join(extra_removed)}")

        extra_replaced = [
            f"{bad} -> {good}" for bad, good in cleanup.replaced_unknowns if bad != bad_opt
        ]
        if extra_replaced:
            hint_parts.append(f"fix option typo(s): {', '.join(extra_replaced)}")

        if cleanup.deduped_options:
            hint_parts.append(
                f"deduplicate repeated option(s): {', '.join(cleanup.deduped_options)}"
            )

        hint = "; ".join(hint_parts) + f", or run '{command_path} --help'."
        return (
            ValidationIssue(
                message=f"No such option: {bad_opt}",
                suggestion=suggestion,
                hint=hint,
                kind="unknown_option",
            ),
            suggested_cmd,
        )

    if isinstance(exc, _click_mod.exceptions.MissingParameter):
        param_hint = exc.param_hint or (
            exc.param.get_error_hint(ctx)
            if getattr(exc, "param", None) is not None and ctx is not None
            else None
        )
        if isinstance(param_hint, Sequence) and not isinstance(param_hint, str):
            param_label = " / ".join(param_hint)
        else:
            param_label = str(param_hint) if param_hint else "required parameter"
        param_type = (
            getattr(exc, "param_type", None)
            or getattr(getattr(exc, "param", None), "param_type_name", None)
            or "parameter"
        )
        hint = f"Provide the missing {param_type} ({param_label}), or run '{command_path} --help'."
        suggested_cmd = None
        if command_path.endswith("review") and "REPOSITORY" in param_label.upper():
            suggested_cmd = f"{command_path} ."
            hint = (
                "Pass a repository directory path (e.g. '.' for the current directory), "
                f"or run '{command_path} --help'."
            )
        return (
            ValidationIssue(
                message=f"Missing {param_type}: {param_label}",
                hint=hint,
                kind="missing_parameter",
            ),
            suggested_cmd,
        )

    if isinstance(exc, _click_mod.exceptions.BadParameter):
        param = getattr(exc, "param", None)
        param_hint = getattr(exc, "param_hint", None)
        if not param_hint and param is not None and ctx is not None:
            param_hint = param.get_error_hint(ctx)
        if isinstance(param_hint, Sequence) and not isinstance(param_hint, str):
            param_label = " / ".join(param_hint)
        else:
            param_label = str(param_hint) if param_hint else ""

        base_msg = (
            f"Invalid value for {param_label}: {exc.format_message()}"
            if param_label and "Invalid value for" not in exc.format_message()
            else exc.format_message()
        )
        param_type = getattr(param, "type", None)
        suggestion: str | None = None
        hint = f"Run '{command_path} --help' for valid usage."
        suggested_cmd = None

        raw_choices = getattr(param_type, "choices", None)
        if raw_choices:
            choices = [str(c) for c in raw_choices]
            choices_str = ", ".join(choices)
            bad_match = _INVALID_CHOICE_RE.search(exc.format_message())
            bad_value = bad_match.group(1) if bad_match else None
            if bad_value:
                lower_map = {c.lower(): c for c in choices}
                close_lower = difflib.get_close_matches(
                    bad_value.lower(),
                    list(lower_map.keys()),
                    n=3,
                    cutoff=0.4,
                )
                matches = [lower_map[c] for c in close_lower]
                if matches:
                    suggestion = ", ".join(matches)
                    opt_name = (
                        param.opts[0]
                        if param is not None and getattr(param, "opts", None)
                        else None
                    )
                    if opt_name:
                        suggested_cmd = reconstruct_command(
                            prog_name,
                            raw_args,
                            [
                                CommandReplacement(
                                    option=opt_name,
                                    old_value=bad_value,
                                    new_value=matches[0],
                                )
                            ],
                        )
            hint = f"Valid choices: {choices_str}."

        return (
            ValidationIssue(
                message=base_msg,
                suggestion=suggestion,
                hint=hint,
                kind="bad_parameter",
            ),
            suggested_cmd,
        )

    if isinstance(exc, _click_mod.exceptions.BadOptionUsage):
        opt_name = getattr(exc, "option_name", "")
        return (
            ValidationIssue(
                message=exc.format_message(),
                hint=f"Check how '{opt_name}' is used via '{command_path} --help'.",
                kind="bad_option_usage",
            ),
            None,
        )

    if isinstance(exc, _click_mod.exceptions.UsageError):
        raw_msg = exc.format_message()
        cmd_match = _NO_SUCH_COMMAND_RE.search(raw_msg)
        if cmd_match:
            bad_cmd = cmd_match.group(1)
            visible_cmds = _collect_visible_commands(ctx)
            matches = difflib.get_close_matches(bad_cmd, visible_cmds, n=3, cutoff=0.5)
            suggestion = ", ".join(matches) if matches else None
            hint = f"Run '{prog_name} --help' to list available commands."
            suggested_cmd = None
            if matches:
                hint = f"Replace '{bad_cmd}' with '{matches[0]}', or run '{prog_name} --help'."
                suggested_cmd = reconstruct_command(
                    prog_name,
                    raw_args,
                    [
                        CommandReplacement(
                            option="",
                            old_value=bad_cmd,
                            new_value=matches[0],
                            is_command=True,
                        )
                    ],
                )
            return (
                ValidationIssue(
                    message=f"No such command '{bad_cmd}'.",
                    suggestion=suggestion,
                    hint=hint,
                    kind="unknown_command",
                ),
                suggested_cmd,
            )

        return (
            ValidationIssue(
                message=raw_msg,
                hint=f"Run '{command_path} --help' for usage information.",
                kind="usage_error",
            ),
            None,
        )

    return (
        ValidationIssue(
            message=exc.format_message() if hasattr(exc, "format_message") else str(exc),
            hint=f"Run '{command_path} --help' for usage information.",
            kind="cli_error",
        ),
        None,
    )


def _handle_click_exception(exc: Any) -> None:
    prog_name, raw_args = _get_prog_and_args()
    issue, suggested_cmd = _format_parse_exception(exc, prog_name, raw_args)
    _render_error_panel(
        title="Command Error",
        issues=[issue],
        suggested_command=suggested_cmd,
    )
    sys.exit(getattr(exc, "exit_code", 2))


class ERBoardCommand(TyperCommand):
    """Typer command subclass preserving custom parse error handling."""


class ERBoardGroup(TyperGroup):
    """Root Typer group rendering fuzzy-suggestion error panels on stderr."""

    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        windows_expand_args: bool = True,
        **extra: Any,
    ) -> Any:
        effective_args = list(sys.argv[1:] if args is None else args)
        effective_prog = Path(prog_name or sys.argv[0] or "erboard").name or "erboard"
        args_token = _ACTIVE_RAW_ARGS.set((effective_prog, effective_args))
        mode_token = _ACTIVE_STANDALONE_MODE.set(standalone_mode)
        try:
            return super().main(
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=standalone_mode,
                windows_expand_args=windows_expand_args,
                **extra,
            )
        finally:
            _ACTIVE_RAW_ARGS.reset(args_token)
            _ACTIVE_STANDALONE_MODE.reset(mode_token)

    def make_context(
        self,
        info_name: str | None,
        args: list[str],
        parent: Any = None,
        **extra: Any,
    ) -> Any:
        try:
            return super().make_context(info_name, args, parent=parent, **extra)
        except _click_mod.exceptions.ClickException as exc:
            if not _ACTIVE_STANDALONE_MODE.get():
                raise
            _handle_click_exception(exc)

    def invoke(self, ctx: Any) -> Any:
        try:
            return super().invoke(ctx)
        except _click_mod.exceptions.ClickException as exc:
            if not _ACTIVE_STANDALONE_MODE.get():
                raise
            _handle_click_exception(exc)


def _has_local_adc_credentials() -> bool:
    """Best-effort purely local ADC file check (zero network calls, zero subprocesses)."""
    cred_env = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if cred_env and Path(cred_env).is_file():
        return True
    home = Path.home()
    posix_adc = home / ".config" / "gcloud" / "application_default_credentials.json"
    if posix_adc.is_file():
        return True
    appdata = os.getenv("APPDATA", "").strip()
    if appdata:
        win_adc = Path(appdata) / "gcloud" / "application_default_credentials.json"
        if win_adc.is_file():
            return True
    return False


def _validate_repository(repository: Path | str) -> ValidationIssue | None:
    repo_path = Path(repository)
    resolved = repo_path.resolve()
    if not repo_path.exists():
        return ValidationIssue(
            message=f"Repository directory does not exist: {resolved}",
            hint="Pass an existing repository directory path (e.g. 'erboard review .').",
            kind="repository",
        )
    if not repo_path.is_dir():
        return ValidationIssue(
            message=f"Repository path is not a directory: {resolved}",
            hint="Pass a directory path rather than a file path.",
            kind="repository",
        )
    return None


def _validate_profiles(
    profile_args: Sequence[str],
) -> tuple[list[ValidationIssue], list[CommandReplacement]]:
    valid_profiles = [rp.value for rp in ReviewProfile]
    valid_set = set(valid_profiles)
    valid_str = ", ".join(valid_profiles)

    issues: list[ValidationIssue] = []
    replacements: list[CommandReplacement] = []
    seen_invalid: set[str] = set()

    for item in profile_args:
        for part in item.split(","):
            cleaned = part.strip()
            if not cleaned:
                continue
            if cleaned.lower() in valid_set:
                continue
            if cleaned in seen_invalid:
                continue
            seen_invalid.add(cleaned)
            matches = difflib.get_close_matches(cleaned.lower(), valid_profiles, n=3, cutoff=0.5)
            suggestion = ", ".join(matches) if matches else None
            hint = f"Valid profiles: {valid_str}."
            if matches:
                replacements.append(
                    CommandReplacement(
                        option="--profile",
                        old_value=cleaned,
                        new_value=matches[0],
                        is_comma_item="," in item,
                    )
                )
            else:
                replacements.append(
                    CommandReplacement(
                        option="--profile",
                        old_value=cleaned,
                        new_value="<profile>",
                        is_comma_item="," in item,
                        is_placeholder=True,
                    )
                )
            issues.append(
                ValidationIssue(
                    message=f"Unknown review profile '{cleaned}'.",
                    suggestion=suggestion,
                    hint=hint,
                    kind="profile",
                )
            )

    return issues, replacements


def _get_static_agent_names() -> list[str]:
    """Discover registered agent names statically without creating a live LLM client."""
    return create_default_agent_registry(None).names()


def _validate_skip_agents_preflight(
    skip_args: Sequence[str],
) -> tuple[list[str], list[ValidationIssue], list[CommandReplacement]]:
    parsed_skip = parse_skip_agents(skip_args)
    if not parsed_skip:
        return [], [], []

    valid_names = _get_static_agent_names()
    valid_set = set(valid_names)
    skippable_names = [n for n in valid_names if n != "repository-analyst"]

    issues: list[ValidationIssue] = []
    replacements: list[CommandReplacement] = []

    if "repository-analyst" in parsed_skip:
        issues.append(
            ValidationIssue(
                message=(
                    "'repository-analyst' is a required foundation agent and cannot be skipped."
                ),
                hint=(
                    "Remove 'repository-analyst' from --skip; it provides repository "
                    "intelligence required by all specialist agents."
                ),
                kind="skip",
            )
        )

    unknown = [name for name in parsed_skip if name not in valid_set]
    if unknown:
        unknown_str = ", ".join(repr(u) for u in unknown)
        valid_str = ", ".join(sorted(skippable_names))
        suggestions: list[str] = []
        for bad in unknown:
            matches = difflib.get_close_matches(bad.lower(), skippable_names, n=3, cutoff=0.5)
            if matches:
                suggestions.append(f"{bad} -> {', '.join(matches)}")
                replacements.append(
                    CommandReplacement(
                        option="--skip",
                        old_value=bad,
                        new_value=matches[0],
                        is_comma_item=True,
                    )
                )
        issues.append(
            ValidationIssue(
                message=f"Unknown agent(s) to skip: {unknown_str}. Valid agents are: {valid_str}",
                suggestion="; ".join(suggestions) if suggestions else None,
                hint=(
                    f"Use valid specialist agent names with --skip "
                    f"(e.g. {', '.join(skippable_names[:4])}, ...)."
                ),
                kind="skip",
            )
        )

    return parsed_skip, issues, replacements


def _validate_thinking_level_preflight(
    *,
    thinking_level: str | None,
    provider: LLMProviderName,
    model: str | None,
) -> tuple[list[ValidationIssue], list[CommandReplacement]]:
    issues: list[ValidationIssue] = []
    replacements: list[CommandReplacement] = []
    allowed_str = ", ".join(ALLOWED_THINKING_LEVELS)

    normalized: str | None = None
    if thinking_level is not None:
        try:
            normalized = normalize_thinking_level(thinking_level, label="thinking-level")
        except ValueError:
            matches = difflib.get_close_matches(
                thinking_level.strip().lower(),
                ALLOWED_THINKING_LEVELS,
                n=3,
                cutoff=0.45,
            )
            suggestion = ", ".join(matches) if matches else None
            if matches:
                replacements.append(
                    CommandReplacement(
                        option="--thinking-level",
                        old_value=thinking_level,
                        new_value=matches[0],
                    )
                )
                hint = (
                    f"Use one of the allowed values ({allowed_str}), "
                    f"or omit --thinking-level to use the model default."
                )
            else:
                hint = (
                    f"Allowed values: {allowed_str}. "
                    "Pass one of these or omit --thinking-level to use the model default."
                )
            issues.append(
                ValidationIssue(
                    message=f"Invalid thinking-level: '{thinking_level}'. "
                    f"Allowed values: {allowed_str}.",
                    suggestion=suggestion,
                    hint=hint,
                    kind="thinking_level",
                )
            )
            if not matches:
                replacements.append(
                    CommandReplacement(
                        option="--thinking-level",
                        old_value=thinking_level,
                        new_value="<level>",
                        is_placeholder=True,
                    )
                )
            return issues, replacements
    elif provider in (LLMProviderName.GEMINI, LLMProviderName.VERTEX_AI):
        from erboard.llm.settings import get_gemini_thinking_level

        env_level = get_gemini_thinking_level()
        if env_level is not None:
            try:
                normalized = normalize_thinking_level(env_level, label="thinking-level")
            except ValueError:
                issues.append(
                    ValidationIssue(
                        message=f"Invalid thinking-level: '{env_level}'. "
                        f"Allowed values: {allowed_str}.",
                        hint=(
                            "Update ERB_GEMINI_THINKING_LEVEL to one of: "
                            f"{allowed_str}, or unset it."
                        ),
                        kind="thinking_level",
                    )
                )
                return issues, replacements

    if normalized is not None and provider in (LLMProviderName.GEMINI, LLMProviderName.VERTEX_AI):
        effective_model = model or get_provider_model(provider)
        thinking_info = get_model_thinking_info(effective_model)
        if thinking_info is not None:
            supported_levels: list[str] = thinking_info.get("supported_levels", [])
            if not supported_levels:
                issues.append(
                    ValidationIssue(
                        message=(
                            f"Model '{effective_model}' does not support --thinking-level "
                            "(uses thinking_budget on generateContent)."
                        ),
                        hint=(
                            "Omit --thinking-level or switch to a model that supports "
                            "thinking levels (e.g. gemini-3.5-flash-lite, gemini-3.8-flash, "
                            "gemini-4-hydrogen)."
                        ),
                        kind="thinking_level",
                    )
                )
            elif normalized not in supported_levels:
                supported_str = ", ".join(supported_levels)
                default_lvl = thinking_info.get("default_level")
                rec_lvl = default_lvl if default_lvl in supported_levels else supported_levels[0]
                if thinking_level is not None:
                    replacements.append(
                        CommandReplacement(
                            option="--thinking-level",
                            old_value=thinking_level,
                            new_value=rec_lvl,
                        )
                    )
                issues.append(
                    ValidationIssue(
                        message=(
                            f"Model '{effective_model}' does not support --thinking-level "
                            f"{normalized}. Supported levels: {supported_str}."
                        ),
                        suggestion=rec_lvl,
                        hint=f"Pass one of: {supported_str}.",
                        kind="thinking_level",
                    )
                )

    return issues, replacements


def _validate_zdr_constraints(
    *,
    zdr: bool,
    provider: LLMProviderName,
    model: str | None,
) -> ValidationIssue | None:
    if not zdr:
        return None
    if provider != LLMProviderName.OPENROUTER:
        return ValidationIssue(
            message=_NON_OPENROUTER_ZDR_ERROR,
            hint="Pass --openrouter with a paid ZDR-compatible model, or remove --zdr.",
            kind="zdr",
        )
    effective_model = model or get_provider_model(LLMProviderName.OPENROUTER)
    if is_free_openrouter_model(effective_model):
        return ValidationIssue(
            message=_free_model_zdr_error(effective_model),
            hint="Choose a non-free model with '--model <model>' or remove --zdr.",
            kind="zdr",
        )
    return None


def _validate_non_interactive_credentials(
    *,
    provider: LLMProviderName,
    vertex_project: str | None,
    vertex_location: str | None,
    repository: Path,
) -> tuple[ValidationIssue | None, str | None]:
    """Check local auth readiness strictly offline (zero network calls, zero ADC refresh)."""
    if provider == LLMProviderName.GEMINI:
        if not os.getenv("ERB_GEMINI_API_KEY", "").strip():
            return (
                ValidationIssue(
                    message=(
                        "Missing Gemini API key (ERB_GEMINI_API_KEY) in non-interactive mode."
                    ),
                    hint=(
                        "Set ERB_GEMINI_API_KEY in your environment or ~/.erboard/.env, "
                        "or run 'erboard setup --provider gemini'."
                    ),
                    kind="credentials",
                ),
                None,
            )
        return None, None

    if provider == LLMProviderName.OPENROUTER:
        if not os.getenv("ERB_OPENROUTER_API_KEY", "").strip():
            return (
                ValidationIssue(
                    message=(
                        "Missing OpenRouter API key (ERB_OPENROUTER_API_KEY) "
                        "in non-interactive mode."
                    ),
                    hint=(
                        "Set ERB_OPENROUTER_API_KEY in your environment or ~/.erboard/.env, "
                        "or run 'erboard setup --provider openrouter'."
                    ),
                    kind="credentials",
                ),
                None,
            )
        return None, None

    if provider == LLMProviderName.VERTEX_AI:
        proj = (
            vertex_project
            or os.getenv("ERB_VERTEX_PROJECT")
            or os.getenv("GOOGLE_CLOUD_PROJECT")
            or ""
        ).strip()
        v_key = os.getenv("ERB_VERTEX_API_KEY", "").strip()
        if not proj and not v_key:
            from erboard.llm.vertex_diagnostics import (
                VertexAuthState,
                format_vertex_unconfigured_panel,
            )

            location = (
                vertex_location
                or os.getenv("ERB_VERTEX_LOCATION")
                or os.getenv("GOOGLE_CLOUD_LOCATION")
                or "global"
            ).strip()
            offline_state = VertexAuthState(
                mode="none",
                project=None,
                project_source=None,
                location=location or "global",
                location_source=None,
                key_source=None,
                ignored_gemini_key=bool(os.getenv("ERB_GEMINI_API_KEY", "").strip()),
                adc_available=_has_local_adc_credentials(),
                gcloud_installed=shutil.which("gcloud") is not None,
                gcloud_project_hint=None,
            )
            panel_msg = format_vertex_unconfigured_panel(
                offline_state,
                target_repo=str(repository),
            )
            return (
                ValidationIssue(
                    message=(
                        "Vertex AI is not configured in non-interactive mode "
                        "(missing GCP project ID or ERB_VERTEX_API_KEY)."
                    ),
                    hint=(
                        "Pass --vertex-project <PROJECT_ID>, set ERB_VERTEX_PROJECT or "
                        "ERB_VERTEX_API_KEY, or run 'erboard setup --provider vertex-ai'."
                    ),
                    kind="vertex_unconfigured",
                ),
                panel_msg,
            )
        return None, None

    return None, None


def validate_review_command(
    *,
    repository: Path | str,
    format: OutputFormat,
    fail_on: FailureThreshold,
    output: Path | None,
    provider: LLMProviderName | None,
    vertex_project: str | None,
    vertex_location: str | None,
    zdr: bool,
    model: str | None,
    thinking_level: str | None,
    profile: Sequence[str],
    skip: Sequence[str],
    agent_config: Path | None,
    trust_repo_env: bool,
    trust_repo_config: bool,
    serve: bool | None,
    refresh_ui: bool,
    include_hiring_signals: bool,
    debug: bool,
    check_credentials: bool = False,
) -> ReviewPreflightResult:
    """Validate all locally verifiable `erboard review` options in a single offline pass."""
    issues: list[ValidationIssue] = []
    replacements: list[CommandReplacement] = []
    vertex_panel_msg: str | None = None

    effective_provider = provider or LLMProviderName.GEMINI
    repo_path = Path(repository)

    # 1. Repository path
    repo_issue = _validate_repository(repo_path)
    if repo_issue is not None:
        issues.append(repo_issue)
        replacements.append(
            CommandReplacement(
                option="",
                old_value=str(repository),
                new_value="<repo-path>",
                is_positional=True,
                is_placeholder=True,
            )
        )

    # 2. ZDR compatibility (mirrors resolve_review_config checks)
    from erboard.llm.settings import get_openrouter_zdr

    effective_zdr = bool(
        zdr or (effective_provider == LLMProviderName.OPENROUTER and get_openrouter_zdr())
    )
    if effective_provider != LLMProviderName.OPENROUTER:
        effective_zdr = bool(zdr)
    zdr_issue = _validate_zdr_constraints(
        zdr=effective_zdr,
        provider=effective_provider,
        model=model,
    )
    if zdr_issue is not None:
        issues.append(zdr_issue)

    # 3. Profile values
    profile_issues, profile_reps = _validate_profiles(profile)
    issues.extend(profile_issues)
    replacements.extend(profile_reps)

    # 4. --skip agent names (static registry discovery, zero LLM client creation)
    parsed_skip, skip_issues, skip_reps = _validate_skip_agents_preflight(skip)
    issues.extend(skip_issues)
    replacements.extend(skip_reps)

    # 5. --thinking-level value + local model compatibility check
    thinking_issues, thinking_reps = _validate_thinking_level_preflight(
        thinking_level=thinking_level,
        provider=effective_provider,
        model=model,
    )
    issues.extend(thinking_issues)
    replacements.extend(thinking_reps)

    # 6. --agent-config loading/parsing before privacy prompt
    loaded_agent_config: AgentConfig | None = None
    if agent_config is not None:
        try:
            loaded_agent_config = AgentConfigLoader().load(
                target_repo=repo_path if repo_issue is None else None,
                config_path=agent_config,
                trust_repo_config=trust_repo_config,
            )
        except ValueError as exc:
            issues.append(
                ValidationIssue(
                    message=str(exc),
                    hint=(
                        "Verify the path passed to --agent-config points to a valid "
                        "JSON agent configuration file."
                    ),
                    kind="agent_config",
                )
            )
    elif not issues and repo_issue is None:
        try:
            loaded_agent_config = AgentConfigLoader().load(
                target_repo=repo_path,
                config_path=None,
                trust_repo_config=trust_repo_config,
            )
        except ValueError as exc:
            issues.append(
                ValidationIssue(
                    message=str(exc),
                    hint="Fix or remove the invalid agent_config.json file and retry.",
                    kind="agent_config",
                )
            )

    # 7. Non-interactive local credential readiness (offline only)
    if check_credentials:
        cred_issue, panel_msg = _validate_non_interactive_credentials(
            provider=effective_provider,
            vertex_project=vertex_project,
            vertex_location=vertex_location,
            repository=repo_path,
        )
        if cred_issue is not None:
            issues.append(cred_issue)
            vertex_panel_msg = panel_msg

    if issues:
        return ReviewPreflightResult(
            issues=issues,
            parsed_skip=parsed_skip,
            loaded_agent_config=loaded_agent_config,
            replacements=replacements,
            vertex_unconfigured_message=vertex_panel_msg,
        )

    # Build canonical ReviewConfig & LLMConfig once everything passes
    try:
        review_config = resolve_review_config(
            repository=repo_path,
            format=format,
            fail_on=fail_on,
            output=output,
            provider=provider,
            vertex_project=vertex_project,
            vertex_location=vertex_location,
            zdr=zdr,
            model=model,
            thinking_level=thinking_level,
            profile=profile,
            progress=True,
            debug=debug,
            skip=parsed_skip,
            agent_config=agent_config,
            trust_repo_env=trust_repo_env,
            trust_repo_config=trust_repo_config,
            serve=serve,
            refresh_ui=refresh_ui,
            include_hiring_signals=include_hiring_signals,
        )
        llm_config = review_config.build_llm_config()
    except LLMConfigurationError as exc:
        return ReviewPreflightResult(
            issues=[ValidationIssue(message=str(exc), kind="llm_config")],
            parsed_skip=parsed_skip,
            loaded_agent_config=loaded_agent_config,
        )
    except ValueError as exc:
        return ReviewPreflightResult(
            issues=[ValidationIssue(message=str(exc), kind="validation")],
            parsed_skip=parsed_skip,
            loaded_agent_config=loaded_agent_config,
        )

    return ReviewPreflightResult(
        issues=[],
        review_config=review_config,
        llm_config=llm_config,
        parsed_skip=parsed_skip,
        loaded_agent_config=loaded_agent_config,
    )


__all__ = [
    "CommandReplacement",
    "ERBoardCommand",
    "ERBoardGroup",
    "OptionCleanupResult",
    "ReviewPreflightResult",
    "ValidationIssue",
    "cleanup_command_options",
    "reconstruct_command",
    "redact_sensitive_args",
    "render_review_validation_errors",
    "validate_review_command",
]
