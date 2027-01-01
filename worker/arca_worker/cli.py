"""CLI entrypoint for `arca-worker` (Mac local daemon, one-shot runs, and launchd installer)."""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import socket
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from arca_worker.executors.agy_cli import AgyCliExecutor, DryRunExecutor
from arca_worker.interfaces import AgentExecutor, IssueTracker
from arca_worker.publishers.github_cli import GitHubCliPublisher
from arca_worker.publishers.github_issues import GitHubIssueTracker
from arca_worker.queues.arca_api import DEFAULT_API_URL, ArcaApiQueue
from arca_worker.runner import FeatureWorker

LAUNCHD_LABEL = "com.arca.feature-worker"


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _load_env_file(env_path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines from ~/.arca-worker/config.env without mutating os.environ."""
    parsed: dict[str, str] = {}
    if not env_path.is_file():
        return parsed
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            parsed[key] = val
    return parsed


def _get_cfg(key: str, file_env: dict[str, str], default: str = "") -> str:
    return (os.environ.get(key) or file_env.get(key) or default).strip()


def _build_executor(args: argparse.Namespace, file_env: dict[str, str]) -> AgentExecutor:
    kind = args.executor
    if kind == "dry_run":
        return DryRunExecutor()
    return AgyCliExecutor(
        agy_bin=args.agy_bin,
        model=args.model or _get_cfg("ARCA_WORKER_MODEL", file_env) or None,
        effort=args.effort or _get_cfg("ARCA_WORKER_EFFORT", file_env) or None,
        sandbox=not args.no_sandbox,
        remote_agent=(kind == "agy_remote"),
        remote_project=_get_cfg("ARCA_REMOTE_PROJECT", file_env) or None,
        skip_permissions=not args.strict_permissions,
    )


def _build_worker(args: argparse.Namespace) -> FeatureWorker:
    env_file = Path(args.env_file).expanduser()
    file_env = _load_env_file(env_file)

    api_key = _get_cfg("ARCA_API_KEY", file_env)
    api_url = _get_cfg("ARCA_API_URL", file_env, DEFAULT_API_URL)
    repo_path = Path(
        args.repo_path or _get_cfg("ARCA_REPO_PATH", file_env, str(_default_repo_root()))
    ).expanduser()
    runner_id = (
        args.runner_id
        or _get_cfg("ARCA_RUNNER_ID", file_env)
        or f"mac-{socket.gethostname().split('.')[0]}"
    )

    queue = ArcaApiQueue(api_key=api_key, api_url=api_url)
    executor = _build_executor(args, file_env)
    publisher = GitHubCliPublisher(
        repo_path=repo_path,
        keep_worktrees=args.keep_worktrees,
    )
    issue_tracker: IssueTracker | None = None
    if not args.no_github_issues and args.executor != "dry_run":
        raw_authors = args.github_allowed_authors or _get_cfg(
            "ARCA_GITHUB_ALLOWED_AUTHORS", file_env
        )
        allowed = (
            {a.strip().lower() for a in raw_authors.split(",") if a.strip()}
            if raw_authors
            else None
        )
        issue_tracker = GitHubIssueTracker(allowed_authors=allowed)

    return FeatureWorker(
        queue=queue,
        executor=executor,
        publisher=publisher,
        issue_tracker=issue_tracker,
        runner_id=runner_id,
        target_repo=args.target_repo,
        lease_seconds=args.lease_seconds,
        timeout_seconds=args.timeout_seconds,
    )


def _discover_launchd_path() -> str:
    dirs: list[str] = []
    for tool in ("uv", "agy", "gh", "node", "npm", "git"):
        found = shutil.which(tool)
        if found:
            parent = str(Path(found).resolve().parent)
            if parent not in dirs:
                dirs.append(parent)
    for fallback in (
        str(Path.home() / ".local" / "bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
    ):
        if fallback not in dirs:
            dirs.append(fallback)
    return ":".join(dirs)


def render_launchd_plist(
    *,
    worker_dir: Path,
    repo_path: Path,
    env_file: Path,
    poll_seconds: int,
    executor: str,
    uv_bin: str,
    extra_args: list[str] | None = None,
    path_env: str | None = None,
) -> str:
    log_dir = Path.home() / ".arca-worker" / "logs"
    resolved_path = path_env or _discover_launchd_path()
    args = [
        uv_bin,
        "--directory",
        str(worker_dir),
        "run",
        "arca-worker",
        "daemon",
        "--poll-seconds",
        str(poll_seconds),
        "--executor",
        executor,
        "--repo-path",
        str(repo_path),
        "--env-file",
        str(env_file),
        *(extra_args or []),
    ]
    args_xml = "\n".join(f"        <string>{escape(a)}</string>" for a in args)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{LAUNCHD_LABEL}</string>
    <key>WorkingDirectory</key>
    <string>{escape(str(repo_path))}</string>
    <key>ProgramArguments</key>
    <array>
{args_xml}
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>{escape(resolved_path)}</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>60</integer>
    <key>StandardOutPath</key>
    <string>{escape(str(log_dir / 'worker.out.log'))}</string>
    <key>StandardErrorPath</key>
    <string>{escape(str(log_dir / 'worker.err.log'))}</string>
</dict>
</plist>
"""


def _collect_forwarded_args(args: argparse.Namespace) -> list[str]:
    extra: list[str] = []
    if args.target_repo and args.target_repo != "hk1997/arca":
        extra.extend(["--target-repo", args.target_repo])
    if args.runner_id:
        extra.extend(["--runner-id", args.runner_id])
    if args.agy_bin and args.agy_bin != "agy":
        extra.extend(["--agy-bin", args.agy_bin])
    if args.model:
        extra.extend(["--model", args.model])
    if args.effort:
        extra.extend(["--effort", args.effort])
    if args.no_sandbox:
        extra.append("--no-sandbox")
    if args.strict_permissions:
        extra.append("--strict-permissions")
    if args.lease_seconds != 1800:
        extra.extend(["--lease-seconds", str(args.lease_seconds)])
    if args.timeout_seconds != 1200:
        extra.extend(["--timeout-seconds", str(args.timeout_seconds)])
    if args.keep_worktrees:
        extra.append("--keep-worktrees")
    if args.no_github_issues:
        extra.append("--no-github-issues")
    if args.github_allowed_authors:
        extra.extend(["--github-allowed-authors", args.github_allowed_authors])
    return extra


def _install_launchd(args: argparse.Namespace) -> int:
    worker_dir = Path(__file__).resolve().parents[1]
    repo_path = Path(args.repo_path or worker_dir.parent).expanduser().resolve()
    config_dir = Path.home() / ".arca-worker"
    log_dir = config_dir / "logs"
    env_file = Path(args.env_file).expanduser().resolve()
    plist_path = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
    uv_bin = shutil.which("uv") or "/opt/homebrew/bin/uv"

    plist_xml = render_launchd_plist(
        worker_dir=worker_dir,
        repo_path=repo_path,
        env_file=env_file,
        poll_seconds=args.poll_seconds,
        executor=args.executor,
        uv_bin=uv_bin,
        extra_args=_collect_forwarded_args(args),
    )

    if not args.write:
        print(plist_xml)
        print("# Pass --write to save the LaunchAgent plist and create ~/.arca-worker/config.env")
        return 0

    config_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    plist_path.parent.mkdir(parents=True, exist_ok=True)

    if not env_file.exists():
        env_file.write_text(
            f"# Generate a Personal API Key in Arca -> Hub -> MCP & API Keys\n"
            f"ARCA_API_KEY=\n"
            f"ARCA_API_URL={DEFAULT_API_URL}\n"
            f"ARCA_REPO_PATH={repo_path}\n"
            f"# Optional overrides:\n"
            f"# ARCA_WORKER_MODEL=\n"
            f"# ARCA_WORKER_EFFORT=high\n",
            encoding="utf-8",
        )
        os.chmod(env_file, 0o600)
        print(f"Created {env_file} (mode 600) — paste your ARCA_API_KEY into it.")

    plist_path.write_text(plist_xml, encoding="utf-8")
    print(f"Wrote LaunchAgent plist: {plist_path}")
    print("\nNext steps:")
    print(f"  1. Set ARCA_API_KEY in {env_file}")
    print(f"  2. Start worker: launchctl bootstrap gui/$(id -u) {plist_path}")
    print(f"  3. Logs: tail -f {log_dir / 'worker.out.log'} {log_dir / 'worker.err.log'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arca-worker",
        description="Pluggable autonomous feature worker for Arca",
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--env-file",
        default=str(Path.home() / ".arca-worker" / "config.env"),
        help="Path to env file containing ARCA_API_KEY",
    )
    common.add_argument("--repo-path", default="", help="Local path to the Arca git repository")
    common.add_argument("--target-repo", default="hk1997/arca", help="GitHub owner/repo filter")
    common.add_argument("--runner-id", default="", help="Unique identifier for this worker")
    common.add_argument(
        "--executor",
        choices=["agy_local", "agy_remote", "dry_run"],
        default="agy_local",
        help="Agent execution backend (swap to agy_remote anytime)",
    )
    common.add_argument("--agy-bin", default="agy", help="Path to Antigravity CLI binary")
    common.add_argument("--model", default="", help="Optional model override for agy")
    common.add_argument("--effort", default="", help="Optional reasoning effort override")
    common.add_argument(
        "--no-sandbox",
        action="store_true",
        help="Disable agy --sandbox flag (sandbox is enabled by default)",
    )
    common.add_argument(
        "--strict-permissions",
        action="store_true",
        help="Use --mode plan/auto instead of --dangerously-skip-permissions (may prompt/deny)",
    )
    common.add_argument("--lease-seconds", type=int, default=1800)
    common.add_argument("--timeout-seconds", type=int, default=1200)
    common.add_argument("--keep-worktrees", action="store_true")
    common.add_argument(
        "--no-github-issues",
        action="store_true",
        help="Disable GitHub Issue plan notifications and /approve slash-command polling",
    )
    common.add_argument(
        "--github-allowed-authors",
        default="",
        help="Comma-separated GitHub usernames allowed to trigger /approve or agent-feature issues",
    )
    common.add_argument("--verbose", action="store_true")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("once", parents=[common], help="Claim and execute at most one queued job")

    daemon_p = sub.add_parser("daemon", parents=[common], help="Continuously poll for queued jobs")
    daemon_p.add_argument("--poll-seconds", type=int, default=60)

    launchd_p = sub.add_parser(
        "install-launchd",
        parents=[common],
        help="Render or install macOS LaunchAgent plist",
    )
    launchd_p.add_argument("--poll-seconds", type=int, default=60)
    launchd_p.add_argument("--write", action="store_true", help="Write plist & config.env to disk")

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.command == "install-launchd":
        raise SystemExit(_install_launchd(args))

    worker = _build_worker(args)
    if args.command == "once":
        worked = worker.run_once()
        if not worked:
            logging.getLogger(__name__).info("No actionable Arca feature jobs in queue.")
        raise SystemExit(0)

    if args.command == "daemon":
        worker.serve_forever(poll_seconds=args.poll_seconds)


if __name__ == "__main__":
    main(sys.argv[1:])
