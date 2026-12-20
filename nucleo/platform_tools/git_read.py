"""Bounded local Git inspection for explicitly granted Windows repositories."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

from .registry import ToolError

_MAX_OUTPUT = 64 * 1024
_SECTION = re.compile(r'^\s*\[([a-z0-9.-]+)(?:\s+"[^"]+")?\]\s*(?:[;#].*)?$', re.I)
_SETTING = re.compile(r"^\s*([a-z][a-z0-9-]*)\s*(?:=([^\r\n]*))?$", re.I)
_CORE = frozenset({"repositoryformatversion", "filemode", "bare", "logallrefupdates", "symlinks",
                   "ignorecase", "autocrlf", "safecrlf", "precomposeunicode"})
_PASSIVE = frozenset({"remote", "branch", "user"})


def verify_config(raw: bytes) -> None:
    section = ""
    settings = {}
    for row in raw.decode("utf-8-sig").splitlines():
        if not row.strip() or row.lstrip().startswith(("#", ";")):
            continue
        if row.endswith("\\"):
            raise ToolError("repository_configuration_unsupported")
        if match := _SECTION.fullmatch(row):
            section = match[1].lower()
            if section not in _PASSIVE | {"core"}:
                raise ToolError("repository_configuration_unsupported")
            continue
        match = _SETTING.fullmatch(row)
        if not match or not section:
            raise ToolError("repository_configuration_unsupported")
        key, value = match[1].lower(), (match[2] or "").strip().lower()
        if section == "core":
            if key not in _CORE or key in settings:
                raise ToolError("repository_configuration_unsupported")
            settings[key] = value
    if settings.get("bare", "false") != "false" or settings.get("repositoryformatversion", "0") != "0":
        raise ToolError("repository_layout_unsupported")


def trusted_git() -> Path:
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion",
                        access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
        for name in ("ProgramFilesDir", "ProgramFilesDir (x86)"):
            try:
                base, _ = winreg.QueryValueEx(key, name)
            except FileNotFoundError:
                continue
            candidate = Path(base) / "Git" / "cmd" / "git.exe"
            if candidate.is_file():
                return candidate
    raise ToolError("git_not_available", "not_available")


def _bounded(argv: list[str], env: dict, deadline: int) -> tuple[bytes, int, bool]:
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                          env=env, shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        output: Queue = Queue(1)

        def read():
            try:
                output.put(proc.stdout.read(_MAX_OUTPUT + 1))
            except OSError:
                output.put(None)

        reader = Thread(target=read, daemon=True)
        reader.start()
        try:
            raw = output.get(timeout=deadline / 1000)
            if raw is None:
                raise ToolError("git_read_failed", "failed")
            if len(raw) > _MAX_OUTPUT:
                proc.kill()
                return raw[:_MAX_OUTPUT], proc.wait(timeout=1), True
            return raw, proc.wait(timeout=1), False
        except (Empty, subprocess.TimeoutExpired) as error:
            raise ToolError("git_timeout", "timeout") from error
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=1)
            reader.join(timeout=1)


class GitReader:
    def __init__(self, files):
        self.files = files

    def query(self, root: Path, tool: str, args: dict, timeout_ms: int) -> tuple[str, str, dict]:
        commands = {
            "git.status": lambda: ["status", "--porcelain=v2", "--branch", "-z", "--untracked-files=normal",
                                   "--ignore-submodules=all"],
            "git.log": lambda: ["log", f"-{args['limit']}", "--format=%H%x09%cI", "--no-show-signature"],
            "git.diff": lambda: ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--ignore-submodules=all",
                                 *(["--cached"] if args["scope"] == "staged" else []), "--"],
        }
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                   GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_ALLOW_PROTOCOL="")
        with self.files.parents(root, (".git",)) as metadata:
            for relative in ("objects/info/alternates", "objects/info/http-alternates", "config.worktree", "commondir"):
                if os.path.lexists(metadata / relative):
                    raise ToolError("repository_layout_unsupported")
            with self.files.file(metadata / "config") as config:
                raw = config.read(_MAX_OUTPUT + 1)
                if len(raw) > _MAX_OUTPUT:
                    raise ToolError("git_config_size_limit")
                verify_config(raw)
                argv = [
                    str(trusted_git()), "--no-pager", "--no-optional-locks", "-C", str(root),
                    "-c", "core.fsmonitor=false", "-c", f"core.attributesFile={os.devnull}",
                    "-c", "submodule.recurse=false", *commands[tool](),
                ]
                output, exit_code, truncated = _bounded(argv, env, timeout_ms)
        base = {"repo_id": args["repo_id"], "truncated": truncated}
        if truncated:
            return "failed", "git_output_limit", base
        if exit_code:
            return "failed", "git_nonzero_exit", base
        text = output.decode("utf-8", errors="replace")
        if tool == "git.diff":
            from nucleo.privacy import redact

            data = {"diff": "\n".join(redact(line) for line in text.splitlines())}
        elif tool == "git.log":
            data = {"commits": [dict(zip(("oid", "timestamp"), line.split("\t", 1))) for line in text.splitlines() if line]}
        else:
            records = text.split("\0")
            branch = next((line.removeprefix("# branch.head ") for line in records if line.startswith("# branch.head ")), "")
            changes = [line for line in records if line and not line.startswith("# ")]
            data = {"branch": branch, "detached": branch == "(detached)", "dirty": bool(changes), "entries": len(changes)}
        return "succeeded", "git_read_verified", base | data
