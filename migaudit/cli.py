"""命令行入口：启动控制台、生成演示、直接执行审计。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Optional

from . import APP_SUBTITLE, __version__
from .checks import CHECK_CATALOG
from .demo import DEMO_JOB_NAME, seed_demo
from .engine import normalize_job, run_audit
from .report import render_csv, render_html, render_json
from .secrets import SecretBox, resolve_job_config
from .server import serve
from .store import Store
from .util import RUN_STATUS_LABEL, SEVERITY_LABEL, new_id, now_iso, short_error


def _paths(args: argparse.Namespace) -> tuple:
    base = os.path.abspath(getattr(args, "base_dir", None) or os.getcwd())
    data = os.path.abspath(getattr(args, "data_dir", None) or os.path.join(base, "data"))
    os.makedirs(data, exist_ok=True)
    return base, data


def _print_progress(percent: int, label: str) -> None:
    bar_width = 22
    filled = int(bar_width * percent / 100)
    bar = "█" * filled + "░" * (bar_width - filled)
    sys.stderr.write(f"\r  {bar} {percent:3d}%  {label[:48]:<48}")
    sys.stderr.flush()


def _export(result: dict, directory: str) -> list:
    os.makedirs(directory, exist_ok=True)
    run_id = result.get("id") or "run"
    outputs = []
    for extension, renderer in (
        ("html", render_html),
        ("json", render_json),
        ("csv", render_csv),
    ):
        path = os.path.join(directory, f"migaudit_{run_id}.{extension}")
        mode = "w" if extension != "csv" else "w"
        with open(path, mode, encoding="utf-8") as handle:
            handle.write(renderer(result))
        outputs.append(path)
    return outputs


def _run_and_store(
    store: Store,
    job_id: Optional[str],
    config: dict,
    base_dir: str,
    quiet: bool = False,
) -> dict:
    run_id = new_id("run")
    started_at = now_iso()
    name = config.get("name") or "未命名审计任务"
    store.create_run(run_id, job_id or "adhoc", name, started_at)
    if not quiet:
        print(f"\n  开始审计：{name}")
        print(f"  运行 ID：{run_id}\n", flush=True)
    result = run_audit(
        config,
        base_dir=base_dir,
        progress=None if quiet else _print_progress,
    )
    result["id"] = run_id
    result["job_id"] = job_id or "adhoc"
    result["job_name"] = name
    store.finish_run(run_id, result)
    if not quiet:
        sys.stderr.write("\n")
    return result


def _print_result(result: dict, export_paths: Optional[list] = None) -> None:
    summary = result.get("summary") or {}
    label = RUN_STATUS_LABEL.get(result.get("status"), result.get("status"))
    print(f"\n  审计结论：{label}")
    print(f"  {summary.get('verdict') or '-'}")
    print(
        f"  表 {summary.get('tables', 0)} · 检查 {summary.get('checks', 0)} · "
        f"通过 {summary.get('passed', 0)} · 警告 {summary.get('warned', 0)} · "
        f"失败 {summary.get('failed', 0)} · 错误 {summary.get('errored', 0)}"
    )
    if summary.get("rows_known"):
        print(
            f"  行数：源 {summary.get('source_rows', 0):,} → 目标 {summary.get('target_rows', 0):,}"
        )
    problems = []
    for table in result.get("tables") or []:
        for check in table.get("checks") or []:
            if check.get("status") in ("fail", "error"):
                problems.append(f"    ✗ {table.get('name')} · {check.get('name')}：{check.get('message')}")
    if problems:
        print("\n  需要关注：")
        print("\n".join(problems[:12]))
    if export_paths:
        print("\n  报告已生成：")
        for path in export_paths:
            print(f"    {path}")
    print()


def cmd_serve(args: argparse.Namespace) -> int:
    base, data = _paths(args)
    serve(
        host=args.host,
        port=args.port,
        base_dir=base,
        data_dir=data,
        token=args.token,
        read_token=args.read_token,
        tls_cert=args.tls_cert,
        tls_key=args.tls_key,
    )
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    base, data = _paths(args)
    store = Store(os.path.join(data, "migaudit.db"))
    config, info = seed_demo(base, data)
    config = normalize_job(config)
    existing = next((job for job in store.list_jobs() if job.get("name") == DEMO_JOB_NAME), None)
    job = store.save_job(config, job_id=existing["id"] if existing else None)
    print(f"\n  已生成示例电商迁移库（源 {info['source_rows']:,} 行 / {info['tables']} 张表）")
    print(f"  源库：{info['source']}")
    print(f"  目标库：{info['target']}")
    print(f"  审计任务：{job['id']}（{job['name']}）")
    if args.run:
        result = _run_and_store(store, job["id"], job["config"], base, quiet=False)
        paths = _export(result, os.path.join(data, "reports"))
        _print_result(result, paths)
        return 0 if result.get("status") in ("passed", "warned") else 1
    print(f"\n  运行审计：python3 -m migaudit audit --job {job['id']}")
    print(f"  启动界面：./start-gui.sh\n")
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    base, data = _paths(args)
    store = Store(os.path.join(data, "migaudit.db"))
    job_id: Optional[str] = None
    if args.config:
        try:
            with open(args.config, "r", encoding="utf-8") as handle:
                config = json.load(handle)
        except (OSError, ValueError) as exc:
            print(f"无法读取任务配置：{short_error(exc)}", file=sys.stderr)
            return 2
    else:
        if not args.job:
            print("请通过 --job 指定任务 ID，或通过 --config 指定 JSON 配置文件", file=sys.stderr)
            return 2
        job = store.get_job(args.job)
        if job is None:
            print(f"任务不存在：{args.job}", file=sys.stderr)
            return 2
        job_id = job["id"]
        config = job["config"]
    try:
        config = normalize_job(config)
        config = resolve_job_config(config, SecretBox(data))
    except ValueError as exc:
        print(f"任务配置无效：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"无法解密任务凭据：{short_error(exc)}", file=sys.stderr)
        return 2
    result = _run_and_store(store, job_id, config, base, quiet=args.quiet)
    paths = None
    if not args.no_export:
        paths = _export(result, args.export_dir or os.path.join(data, "reports"))
    _print_result(result, paths)
    return 0 if result.get("status") in ("passed", "warned") else 1


def cmd_gui(args: argparse.Namespace) -> int:
    """Open the native desktop window (WKWebView / WebKit2GTK)."""
    import subprocess

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = os.path.join(root, "start-gui.sh")
    if not os.path.isfile(script):
        print("找不到 start-gui.sh；请在项目目录中运行。", file=sys.stderr)
        return 2
    try:
        subprocess.Popen([script], cwd=root, start_new_session=True)
    except Exception as exc:
        print(f"无法启动原生窗口：{exc}", file=sys.stderr)
        return 1
    return 0


def cmd_checks(args: argparse.Namespace) -> int:
    print(f"\n  MigraAudit v{__version__} · 检查项\n")
    print(f"  {'ID':<12}{'名称':<16}{'范围':<7}{'级别':<7}说明")
    print("  " + "─" * 96)
    for item in CHECK_CATALOG:
        if item.get("internal"):
            continue
        scope = "全库" if item["scope"] == "run" else "表级"
        severity = SEVERITY_LABEL.get(item["severity"], item["severity"])
        print(
            f"  {item['id']:<12}{item['name']:<16}{scope:<7}"
            f"{severity:<7}{item['description']}"
        )
    print()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migaudit",
        description=f"MigraAudit · {APP_SUBTITLE}",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"MigraAudit {__version__}")
    sub = parser.add_subparsers(dest="command")

    gui_parser = sub.add_parser("gui", help="启动原生 Qt 桌面界面")
    gui_parser.set_defaults(func=cmd_gui)

    serve_parser = sub.add_parser("serve", help="启动无界面的 JSON API 服务")
    serve_parser.add_argument("--host", default="127.0.0.1", help="监听地址")
    serve_parser.add_argument("--port", type=int, default=8787, help="监听端口")
    serve_parser.add_argument("--data-dir", default=None, help="数据目录")
    serve_parser.add_argument("--token", default=None, help="API Token；绑定非回环地址时必填")
    serve_parser.add_argument("--read-token", default=None, help="只读 API Token（仅 GET/HEAD）")
    serve_parser.add_argument("--tls-cert", default=None, help="TLS 证书文件")
    serve_parser.add_argument("--tls-key", default=None, help="TLS 私钥文件")
    serve_parser.set_defaults(func=cmd_serve)

    demo_parser = sub.add_parser("demo", help="生成示例迁移库与审计任务")
    demo_parser.add_argument("--data-dir", default=None, help="数据目录")
    demo_parser.add_argument("--run", action="store_true", help="生成后立即执行审计")
    demo_parser.set_defaults(func=cmd_demo)

    audit_parser = sub.add_parser("audit", help="执行一次审计")
    audit_parser.add_argument("--job", default=None, help="任务 ID")
    audit_parser.add_argument("--config", default=None, help="任务 JSON 配置文件")
    audit_parser.add_argument("--data-dir", default=None, help="数据目录")
    audit_parser.add_argument("--export-dir", default=None, help="报告输出目录")
    audit_parser.add_argument("--no-export", action="store_true", help="不生成报告文件")
    audit_parser.add_argument("--quiet", action="store_true", help="不打印进度")
    audit_parser.set_defaults(func=cmd_audit)

    checks_parser = sub.add_parser("checks", help="列出可用检查项")
    checks_parser.set_defaults(func=cmd_checks)
    return parser


def main(argv: Optional[list] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = ["gui"]
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\n  已取消")
        return 130
    except Exception as exc:  # pragma: no cover - CLI 兜底
        print(f"执行失败：{short_error(exc)}", file=sys.stderr)
        return 2
