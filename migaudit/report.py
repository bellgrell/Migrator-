"""审计报告：自包含 HTML、CSV、JSON 和 PDF 导出。"""
from __future__ import annotations

import csv
import html
import io
import json
from typing import Any, Dict, List, Optional

from . import __version__
from .util import (
    CHECK_STATUS_LABEL,
    RUN_STATUS_LABEL,
    SEVERITY_LABEL,
    parse_iso,
)

STATUS_CLASS = {
    "pass": "pass",
    "warn": "warn",
    "fail": "fail",
    "error": "error",
    "skip": "skip",
    "passed": "pass",
    "warned": "warn",
    "failed": "fail",
    "running": "run",
    "interrupted": "skip",
}

METRIC_LABELS = {
    "source_rows": "源行数",
    "target_rows": "目标行数",
    "row_delta": "行数差异",
    "delta": "差异",
    "delta_pct": "差异比例(%)",
    "tolerance": "容差",
    "within_tolerance": "在容差内",
    "columns": "字段数",
    "source_columns": "源字段数",
    "target_columns": "目标字段数",
    "missing_columns": "缺失字段",
    "extra_columns": "多余字段",
    "type_mismatches": "类型漂移",
    "nullability_drifts": "可空漂移",
    "pk_match": "主键一致",
    "source_pk": "源主键",
    "target_pk": "目标主键",
    "count": "行数",
    "match": "指纹一致",
    "source": "源",
    "target": "目标",
    "sum": "累加",
    "xor": "异或",
    "columns_compared": "比对字段",
    "mismatches": "不一致指标",
    "keys_checked": "检查键数",
    "duplicate_groups": "重复组",
    "duplicate_rows": "重复多出行",
    "skipped_keys": "跳过的键",
    "relations_checked": "检查关系",
    "orphans": "孤儿记录",
    "warnings": "警告",
    "mode": "模式",
    "compared_rows": "对齐行数",
    "changed_rows": "变更行",
    "changed_fields": "变更字段数",
    "missing_in_target": "目标缺失",
    "extra_in_target": "目标多出",
    "source_duplicate_keys": "源重复键",
    "samples_truncated": "样本截断",
    "pk": "主键",
    "buckets": "分区数",
    "mismatched_buckets": "不一致分区",
    "missing_buckets": "缺失分区",
    "extra_buckets": "多余分区",
    "max_delta": "最大偏差",
    "column": "字段",
    "grain": "粒度",
    "source_exists": "源表存在",
    "target_exists": "目标表存在",
    "source_tables": "源表数",
    "target_tables": "目标表数",
    "missing_tables": "缺失表",
    "extra_tables": "多余表",
    "ignored_patterns": "忽略规则",
    "source_version": "源版本",
    "target_version": "目标版本",
}


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _v(value: Any) -> str:
    return "NULL" if value is None else _e(value)


def _status_badge(status: str, label: Optional[str] = None) -> str:
    css = STATUS_CLASS.get(status, "skip")
    text = label or CHECK_STATUS_LABEL.get(status) or RUN_STATUS_LABEL.get(status) or status
    return f'<span class="badge {css}">{_e(text)}</span>'


def _fmt_time(value: Optional[str]) -> str:
    parsed = parse_iso(value or "")
    if not parsed:
        return "—"
    local = parsed.astimezone()
    return local.strftime("%Y-%m-%d %H:%M:%S")


def _fmt_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "—"


def _metric_value(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if value is None:
        return "—"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _metrics_table(metrics: Dict[str, Any]) -> str:
    if not metrics:
        return ""
    rows = []
    for key, value in metrics.items():
        rows.append(
            f"<tr><th>{_e(METRIC_LABELS.get(key, key))}</th><td>{_e(_metric_value(value))}</td></tr>"
        )
    return (
        '<table class="kv"><caption>指标</caption>'
        + "".join(rows)
        + "</table>"
    )


def _key_line(key: Any) -> str:
    if not isinstance(key, list):
        return ""
    parts = [
        f"{_e(item.get('column'))}={_v(item.get('value'))}"
        for item in key
        if isinstance(item, dict)
    ]
    return " · ".join(parts)


def _render_changed(detail: dict) -> str:
    key = _key_line(detail.get("key"))
    fields = detail.get("fields") or []
    rows = "".join(
        f"<tr><td>{_e(field.get('column'))}</td><td class='src'>{_v(field.get('source'))}</td>"
        f"<td class='dst'>{_v(field.get('target'))}</td></tr>"
        for field in fields
    )
    return (
        '<div class="diff">'
        f'<div class="diff-key">主键 {key}</div>'
        '<table class="grid"><thead><tr><th>字段</th><th>源值</th><th>目标值</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
    )


def _render_orphans(detail: dict) -> str:
    samples = detail.get("samples") or []
    columns = detail.get("columns") or []
    header = "".join(f"<th>{_e(name)}</th>" for name in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{_v(cell.get('value'))}</td>" for cell in sample) + "</tr>"
        for sample in samples
        if isinstance(sample, list)
    )
    return (
        '<div class="diff">'
        f'<div class="diff-key">{_e(detail.get("relation"))} · {_e(detail.get("count"))} 条孤儿记录</div>'
        f'<table class="grid"><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>'
    )


def _render_duplicate(detail: dict) -> str:
    key = _key_line(detail.get("key"))
    return (
        '<div class="diff"><div class="diff-key">'
        f'{_e(detail.get("constraint"))}（{_e(", ".join(detail.get("columns") or []))}）'
        f"：{key} 出现 {_e(detail.get('count'))} 次</div></div>"
    )


def _render_partition(detail: dict) -> str:
    return (
        "<tr>"
        f"<td>{_e(detail.get('bucket'))}</td>"
        f"<td>{_fmt_int(detail.get('source'))}</td>"
        f"<td>{_fmt_int(detail.get('target'))}</td>"
        f"<td class='num'>{int(detail.get('delta') or 0):+,}</td>"
        "</tr>"
    )


def _render_column_mismatch(detail: dict) -> str:
    return (
        "<tr>"
        f"<td>{_e(detail.get('column'))}</td>"
        f"<td>{_e(detail.get('metric'))}</td>"
        f"<td class='src'>{_e(detail.get('source'))}</td>"
        f"<td class='dst'>{_e(detail.get('target'))}</td>"
        "</tr>"
    )


def _render_schema_detail(detail: dict) -> str:
    kind = detail.get("kind")
    if kind == "primary_key_mismatch":
        return (
            '<div class="diff"><div class="diff-key">主键不一致：'
            f"源 {_e(detail.get('source'))} → 目标 {_e(detail.get('target'))}</div></div>"
        )
    if kind == "missing_column":
        return f'<span class="chip danger">目标缺失字段 {_e(detail.get("column"))}</span>'
    if kind == "extra_column":
        return f'<span class="chip">目标多出字段 {_e(detail.get("column"))}</span>'
    if kind == "type_mismatch":
        return (
            f'<span class="chip warn">类型漂移 {_e(detail.get("column"))}：'
            f'{_e(detail.get("source"))} → {_e(detail.get("target"))}</span>'
        )
    if kind == "nullability_drift":
        return (
            f'<span class="chip warn">可空变化 {_e(detail.get("column"))}：'
            f'{_e(detail.get("source"))} → {_e(detail.get("target"))}</span>'
        )
    return ""


def _render_details(details: List[dict]) -> str:
    if not details:
        return ""
    changed = [item for item in details if item.get("kind") == "changed"]
    missing = [item for item in details if item.get("kind") == "missing_in_target"]
    extra = [item for item in details if item.get("kind") == "extra_in_target"]
    groups: List[str] = []

    if changed:
        groups.append(
            f'<h5>字段级差异样本（{len(changed)} 行）</h5>'
            + "".join(_render_changed(item) for item in changed)
        )
    if missing or extra:
        rows = []
        for item in missing:
            rows.append(
                f"<tr><td>{_status_badge('fail', '缺失')}</td><td>{_e(_key_line(item.get('key')))}</td></tr>"
            )
        for item in extra:
            rows.append(
                f"<tr><td>{_status_badge('warn', '多出')}</td><td>{_e(_key_line(item.get('key')))}</td></tr>"
            )
        groups.append(
            "<h5>主键对齐差异</h5>"
            '<table class="grid"><thead><tr><th>类型</th><th>主键</th></tr></thead><tbody>'
            + "".join(rows)
            + "</tbody></table>"
        )
    partitions = [item for item in details if "bucket" in item and "delta" in item]
    if partitions:
        groups.append(
            "<h5>分区差异（按偏差排序）</h5>"
            '<table class="grid"><thead><tr><th>分区</th><th>源</th><th>目标</th><th>差异</th></tr></thead><tbody>'
            + "".join(_render_partition(item) for item in partitions)
            + "</tbody></table>"
        )
    column_mismatches = [item for item in details if item.get("metric_key") and "column" in item]
    if column_mismatches:
        groups.append(
            "<h5>字段分布差异</h5>"
            '<table class="grid"><thead><tr><th>字段</th><th>指标</th><th>源</th><th>目标</th></tr></thead><tbody>'
            + "".join(_render_column_mismatch(item) for item in column_mismatches)
            + "</tbody></table>"
        )
    duplicate_groups = [item for item in details if item.get("kind") == "duplicate_group"]
    if duplicate_groups:
        groups.append(
            "<h5>重复键样本</h5>" + "".join(_render_duplicate(item) for item in duplicate_groups)
        )
    orphans = [item for item in details if item.get("kind") == "orphan_rows"]
    if orphans:
        groups.append(
            "<h5>孤儿记录样本</h5>" + "".join(_render_orphans(item) for item in orphans)
        )
    table_items = [item for item in details if item.get("kind") in ("missing_table", "extra_table")]
    if table_items:
        parts = []
        for item in table_items:
            if item.get("kind") == "missing_table":
                parts.append(f'<span class="chip danger">目标缺失表 {_e(item.get("table"))}</span>')
            else:
                parts.append(f'<span class="chip warn">目标多余表 {_e(item.get("table"))}</span>')
        groups.append("<h5>表清单差异</h5><div class='chips'>" + "".join(parts) + "</div>")

    schema_items = [
        item
        for item in details
        if item.get("kind")
        in ("missing_column", "extra_column", "type_mismatch", "nullability_drift", "primary_key_mismatch")
    ]
    if schema_items:
        groups.append(
            "<h5>结构差异</h5><div class='chips'>"
            + "".join(_render_schema_detail(item) for item in schema_items)
            + "</div>"
        )
    hash_hints = [item for item in details if item.get("kind") == "hash_mismatch"]
    for item in hash_hints:
        groups.append(f"<p class='hint'>{_e(item.get('hint'))}</p>")
    known = (
        len(changed)
        + len(missing)
        + len(extra)
        + len(partitions)
        + len(column_mismatches)
        + len(duplicate_groups)
        + len(orphans)
        + len(schema_items)
        + len(hash_hints)
        + len(table_items)
    )
    leftovers = details[known:] if known < len(details) else []
    if leftovers:
        groups.append(
            "<h5>其它明细</h5><pre class='json'>"
            + _e(json.dumps(leftovers, ensure_ascii=False, indent=2))
            + "</pre>"
        )
    return "".join(groups)


def _check_block(check: dict) -> str:
    details_html = _render_details(check.get("details") or [])
    metrics_html = _metrics_table(check.get("metrics") or {})
    body = ""
    if metrics_html or details_html:
        body = (
            '<details class="check-details"><summary>查看指标与样本</summary>'
            + metrics_html
            + details_html
            + "</details>"
        )
    severity = ""
    if check.get("status") in ("warn", "fail", "error"):
        severity = f'<span class="severity">{_e(SEVERITY_LABEL.get(check.get("severity"), check.get("severity") or ""))}</span>'
    return (
        '<div class="check">'
        '<div class="check-head">'
        f'{_status_badge(check.get("status"))}'
        f'<span class="check-name">{_e(check.get("name") or check.get("id"))}</span>'
        f"{severity}"
        f'<span class="msg">{_e(check.get("message"))}</span>'
        f'<span class="ms">{_fmt_int(check.get("duration_ms"))} ms</span>'
        "</div>"
        f"{body}"
        "</div>"
    )


def render_html(run: Dict[str, Any], job: Optional[dict] = None) -> str:
    summary = run.get("summary") or {}
    tables = run.get("tables") or []
    globals_ = run.get("global_checks") or []
    status = run.get("status", "error")
    source = run.get("source") or {}
    target = run.get("target") or {}

    conn_html = ""
    for label, info in (("源库", source), ("目标库", target)):
        if info.get("type") == "sqlite":
            detail = f"{info.get('path')}（{info.get('size', '-')}）"
        else:
            detail = f"{info.get('host', '')}:{info.get('port', '')} / {info.get('database', '')}"
        conn_html += (
            f'<div class="conn"><span>{_e(label)}</span><strong>{_e(info.get("type", "-"))}</strong>'
            f'<small>{_e(detail)}</small></div>'
        )

    table_sections = []
    for table in tables:
        checks = table.get("checks") or []
        counts = ""
        if table.get("source_rows") is not None:
            counts = (
                f'<span class="rows">{_fmt_int(table.get("source_rows"))} → '
                f'{_fmt_int(table.get("target_rows"))} 行</span>'
            )
        table_sections.append(
            '<section class="table-block">'
            '<div class="table-head">'
            f'{_status_badge(table.get("status"))}'
            f'<h3>{_e(table.get("name"))}</h3>'
            f"{counts}"
            f'<span class="ms">{_fmt_int(table.get("duration_ms"))} ms</span>'
            "</div>"
            + "".join(_check_block(check) for check in checks)
            + "</section>"
        )

    global_html = ""
    if globals_:
        global_html = (
            '<section class="table-block"><div class="table-head">'
            '<h3>全库检查</h3></div>'
            + "".join(_check_block(check) for check in globals_)
            + "</section>"
        )

    sev = summary.get("severity") or {}
    kpis = [
        ("审计表", _fmt_int(summary.get("tables"))),
        ("检查项", _fmt_int(summary.get("checks"))),
        ("失败", _fmt_int(summary.get("failed"))),
        ("警告", _fmt_int(summary.get("warned"))),
        ("源库行数", _fmt_int(summary.get("source_rows"))),
        ("目标库行数", _fmt_int(summary.get("target_rows"))),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><span>{_e(label)}</span><strong>{_e(value)}</strong></div>'
        for label, value in kpis
    )
    job_name = run.get("job_name") or (job or {}).get("name") or "数据迁移审计报告"
    generated = _fmt_time(run.get("started_at"))
    duration = (run.get("duration_ms") or 0) / 1000.0

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(job_name)} · 审计报告</title>
<style>
:root {{ --ink:#111820; --muted:#64748b; --line:#e2e8f0; --bg:#f8fafc;
  --pass:#047857; --pass-bg:#ecfdf5; --warn:#b45309; --warn-bg:#fffbeb;
  --fail:#b91c1c; --fail-bg:#fef2f2; --skip:#64748b; --skip-bg:#f1f5f9; --accent:#0f766e; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--ink);
  font:14px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Segoe UI",sans-serif; }}
.wrap {{ max-width:1060px; margin:0 auto; padding:40px 28px 64px; }}
header.report {{ display:flex; justify-content:space-between; gap:24px; align-items:flex-start;
  padding-bottom:22px; border-bottom:2px solid var(--ink); margin-bottom:26px; }}
.brand {{ font-size:12px; letter-spacing:.18em; text-transform:uppercase; color:var(--accent); font-weight:700; }}
h1 {{ font-size:27px; line-height:1.3; margin:6px 0 8px; letter-spacing:-.01em; }}
.meta {{ color:var(--muted); font-size:12.5px; }}
.meta code {{ font:12px ui-monospace,SFMono-Regular,Menlo,monospace; background:#fff; padding:2px 6px;
  border:1px solid var(--line); border-radius:4px; }}
.verdict {{ display:flex; align-items:center; gap:14px; padding:16px 18px; border-radius:10px;
  background:#fff; border:1px solid var(--line); margin-bottom:22px; }}
.verdict strong {{ font-size:16px; }}
.verdict p {{ margin:2px 0 0; color:var(--muted); font-size:12.5px; }}
.summary {{ display:grid; grid-template-columns:repeat(6,1fr); gap:10px; margin-bottom:18px; }}
.kpi {{ background:#fff; border:1px solid var(--line); border-radius:9px; padding:12px 14px; }}
.kpi span {{ display:block; font-size:11px; color:var(--muted); letter-spacing:.04em; }}
.kpi strong {{ font-size:20px; font-variant-numeric:tabular-nums; }}
.connections {{ display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-bottom:30px; }}
.conn {{ background:#fff; border:1px solid var(--line); border-radius:9px; padding:12px 14px;
  display:grid; grid-template-columns:auto auto 1fr; gap:6px 10px; align-items:center; }}
.conn span {{ font-size:11px; color:var(--muted); }}
.conn strong {{ font:600 12px ui-monospace,Menlo,monospace; color:var(--accent); }}
.conn small {{ grid-column:1/-1; color:var(--muted); font-size:11.5px; word-break:break-all; }}
h2 {{ font-size:13px; letter-spacing:.12em; text-transform:uppercase; color:var(--muted);
  margin:34px 0 12px; padding-bottom:8px; border-bottom:1px solid var(--line); }}
.table-block {{ background:#fff; border:1px solid var(--line); border-radius:10px;
  margin-bottom:14px; overflow:hidden; }}
.table-head {{ display:flex; align-items:center; gap:10px; padding:12px 16px; background:#fbfdff;
  border-bottom:1px solid var(--line); }}
.table-head h3 {{ font-size:15px; margin:0; font-family:ui-monospace,Menlo,monospace; }}
.rows {{ font-size:12px; color:var(--muted); font-variant-numeric:tabular-nums; }}
.ms {{ margin-left:auto; color:#94a3b8; font-size:11px; font-variant-numeric:tabular-nums; }}
.badge {{ display:inline-block; padding:2px 9px; border-radius:999px; font-size:11px; font-weight:600;
  white-space:nowrap; }}
.badge.pass {{ color:var(--pass); background:var(--pass-bg); }}
.badge.warn {{ color:var(--warn); background:var(--warn-bg); }}
.badge.fail,.badge.error {{ color:var(--fail); background:var(--fail-bg); }}
.badge.skip {{ color:var(--skip); background:var(--skip-bg); }}
.badge.run {{ color:#1d4ed8; background:#eff6ff; }}
.check {{ border-bottom:1px solid #f1f5f9; padding:10px 16px; }}
.check:last-child {{ border-bottom:0; }}
.check-head {{ display:flex; align-items:baseline; gap:9px; flex-wrap:wrap; }}
.check-name {{ font-weight:650; font-size:13px; }}
.severity {{ font-size:10.5px; color:#94a3b8; border:1px solid var(--line); border-radius:4px; padding:0 5px; }}
.msg {{ color:#334155; font-size:12.5px; flex:1; min-width:220px; }}
.check-details {{ margin:8px 0 2px 4px; }}
.check-details summary {{ cursor:pointer; color:var(--accent); font-size:12px; }}
table.kv, table.grid {{ border-collapse:collapse; width:100%; margin:9px 0 12px;
  font-size:12px; background:#fff; }}
table.kv {{ width:auto; min-width:320px; }}
table.kv th {{ text-align:left; color:var(--muted); font-weight:500; width:130px; padding:4px 12px 4px 0;
  vertical-align:top; }}
table.kv td {{ padding:4px 0; font-family:ui-monospace,Menlo,monospace; word-break:break-all; }}
table.kv caption {{ text-align:left; font-size:11px; color:#94a3b8; padding-bottom:4px; }}
table.grid th, table.grid td {{ border:1px solid var(--line); padding:5px 9px; text-align:left;
  vertical-align:top; }}
table.grid th {{ background:#f8fafc; font-weight:600; color:#475569; font-size:11px; }}
table.grid td {{ font-family:ui-monospace,Menlo,monospace; font-size:11.5px; word-break:break-word; }}
table.grid td.src {{ color:var(--pass); }} table.grid td.dst {{ color:var(--fail); }}
h5 {{ margin:14px 0 4px; font-size:12px; color:#475569; }}
.diff {{ border:1px solid var(--line); border-radius:7px; padding:8px 10px; margin:7px 0; background:#fcfdff; }}
.diff-key {{ font-family:ui-monospace,Menlo,monospace; font-size:11.5px; color:#334155; }}
.diff table.grid {{ margin:6px 0 0; }}
.chips {{ display:flex; flex-wrap:wrap; gap:6px; margin:8px 0; }}
.chip {{ display:inline-block; font-size:11.5px; padding:3px 8px; border:1px solid var(--line);
  border-radius:5px; background:#f8fafc; }}
.chip.warn {{ color:var(--warn); border-color:#fde68a; background:var(--warn-bg); }}
.chip.danger {{ color:var(--fail); border-color:#fecaca; background:var(--fail-bg); }}
.hint {{ color:var(--warn); background:var(--warn-bg); border:1px solid #fde68a; padding:8px 10px;
  border-radius:6px; font-size:12px; }}
pre.json {{ background:#0f172a; color:#e2e8f0; padding:12px; border-radius:7px; overflow:auto;
  font-size:11px; line-height:1.5; }}
footer {{ margin-top:34px; padding-top:14px; border-top:1px solid var(--line); color:#94a3b8;
  font-size:11.5px; display:flex; justify-content:space-between; gap:12px; flex-wrap:wrap; }}
.empty {{ color:var(--muted); padding:18px; }}
@media (max-width:860px) {{ .summary {{ grid-template-columns:repeat(3,1fr); }}
  .connections {{ grid-template-columns:1fr; }} }}
@media print {{
  body {{ background:#fff; }} .wrap {{ max-width:none; padding:0; }}
  .table-block {{ break-inside:avoid; box-shadow:none; }}
  details.check-details {{ display:block; }}
  details.check-details > summary {{ display:none; }}
  header.report {{ break-after:avoid; }}
}}
</style>
</head>
<body>
<div class="wrap">
<header class="report">
  <div>
    <div class="brand">MigraAudit · 数据迁移审计报告</div>
    <h1>{_e(job_name)}</h1>
    <div class="meta">运行 <code>{_e(run.get("id") or "—")}</code> · {_e(generated)} · 耗时 {duration:.1f}s</div>
  </div>
  <div>{_status_badge(status, RUN_STATUS_LABEL.get(status, status))}</div>
</header>

<div class="verdict">
  {_status_badge(status, RUN_STATUS_LABEL.get(status, status))}
  <div><strong>{_e(summary.get("verdict") or "审计完成")}</strong>
  <p>严重 {_fmt_int(sev.get("critical"))} · 重要 {_fmt_int(sev.get("major"))} ·
  次要 {_fmt_int(sev.get("minor"))} · 提示 {_fmt_int(sev.get("info"))}</p></div>
</div>

<div class="summary">{kpi_html}</div>
<div class="connections">{conn_html}</div>

{global_html or '<div class="empty">无全库检查结果</div>'}

<h2>表级审计明细</h2>
{"".join(table_sections) or '<div class="empty">没有表级结果</div>'}

<footer>
  <span>MigraAudit v{_e(__version__)} · 只读审计，未修改任何源库/目标库数据</span>
  <span>{_e(run.get("finished_at") or "")}</span>
</footer>
</div>
<script>
(function () {{
  var panels = Array.prototype.slice.call(document.querySelectorAll('details'));
  window.addEventListener('beforeprint', function () {{
    panels.forEach(function (panel) {{ panel.dataset.prevOpen = String(panel.open); panel.open = true; }});
  }});
  window.addEventListener('afterprint', function () {{
    panels.forEach(function (panel) {{ panel.open = panel.dataset.prevOpen === 'true'; }});
  }});
}})();
</script>
</body>
</html>"""


def render_csv(run: Dict[str, Any]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        ["任务", "运行ID", "检查范围", "表", "检查项", "状态", "严重级别", "说明", "耗时(ms)", "指标JSON", "明细数"]
    )
    job_name = run.get("job_name") or ""
    run_id = run.get("id") or ""
    for check in run.get("global_checks") or []:
        writer.writerow(
            [
                job_name,
                run_id,
                "全库",
                "",
                check.get("name") or check.get("id"),
                CHECK_STATUS_LABEL.get(check.get("status"), check.get("status")),
                SEVERITY_LABEL.get(check.get("severity"), check.get("severity")),
                check.get("message") or "",
                check.get("duration_ms") or 0,
                json.dumps(check.get("metrics") or {}, ensure_ascii=False),
                len(check.get("details") or []),
            ]
        )
    for table in run.get("tables") or []:
        for check in table.get("checks") or []:
            writer.writerow(
                [
                    job_name,
                    run_id,
                    "表",
                    table.get("name") or "",
                    check.get("name") or check.get("id"),
                    CHECK_STATUS_LABEL.get(check.get("status"), check.get("status")),
                    SEVERITY_LABEL.get(check.get("severity"), check.get("severity")),
                    check.get("message") or "",
                    check.get("duration_ms") or 0,
                    json.dumps(check.get("metrics") or {}, ensure_ascii=False),
                    len(check.get("details") or []),
                ]
            )
    return "\ufeff" + buffer.getvalue()


def render_json(run: Dict[str, Any]) -> str:
    return json.dumps(run, ensure_ascii=False, indent=2)


def render_pdf(run: Dict[str, Any]) -> bytes:
    """生成可直接归档的 PDF 报告（需安装 reportlab）。"""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:  # pragma: no cover - 取决于可选依赖
        raise RuntimeError("PDF 导出需要 reportlab：pip install 'reportlab>=4,<5'") from exc

    font_name = "STSong-Light"
    try:
        pdfmetrics.registerFont(UnicodeCIDFont(font_name))
    except Exception:
        font_name = "Helvetica"

    styles = getSampleStyleSheet()
    base = ParagraphStyle("CJK", parent=styles["Normal"], fontName=font_name, fontSize=8.5, leading=12)
    small = ParagraphStyle("CJKSmall", parent=base, fontSize=7.5, leading=10, textColor=colors.HexColor("#555555"))
    heading = ParagraphStyle("CJKHeading", parent=base, fontSize=15, leading=20, textColor=colors.HexColor("#123b32"), spaceAfter=8)
    sub = ParagraphStyle("CJKSub", parent=base, fontSize=9, leading=13, textColor=colors.HexColor("#556b66"), spaceAfter=4)
    cell = ParagraphStyle("CJKCell", parent=base, fontSize=7.2, leading=9)
    small_cell = ParagraphStyle("CJKSmallCell", parent=small, fontSize=6.5, leading=8)

    def esc(value: Any) -> str:
        return html.escape(str(value if value is not None else ""))

    def p(value: Any, style=cell) -> Paragraph:
        return Paragraph(esc(value), style)

    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=14 * mm, leftMargin=14 * mm,
        topMargin=14 * mm, bottomMargin=14 * mm,
        title=f"MigraAudit · {run.get('job_name') or '审计报告'}",
        author="MigraAudit",
    )
    story = [
        Paragraph("MigraAudit 数据迁移审计报告", heading),
        Paragraph(f"{esc(run.get('job_name') or '未命名审计任务')} · {esc(run.get('id') or '')}", sub),
        Paragraph(
            f"状态：{esc(RUN_STATUS_LABEL.get(run.get('status'), run.get('status')))}　"
            f"开始：{esc(run.get('started_at') or '')}　耗时：{esc(run.get('duration_ms') or 0)} ms　"
            f"版本：{esc(__version__)}",
            small,
        ),
        Spacer(1, 5),
    ]
    summary = run.get("summary") or {}
    summary_rows = [
        ["审计表", "检查项", "通过", "失败", "警告", "错误", "跳过", "源行数", "目标行数"],
        [
            summary.get("tables", 0), summary.get("checks", 0), summary.get("passed", 0),
            summary.get("failed", 0), summary.get("warned", 0), summary.get("errored", 0),
            summary.get("skipped", 0), summary.get("source_rows", 0), summary.get("target_rows", 0),
        ],
    ]
    summary_table = Table(summary_rows, colWidths=[18 * mm] * 9, repeatRows=1)
    summary_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e3f2ed")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#164b3f")),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cadbd5")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7fbfa")]),
    ]))
    story.extend([Paragraph("运行摘要", sub), summary_table, Spacer(1, 8)])

    def checks_table(checks: List[dict], title: str) -> None:
        if not checks:
            return
        story.append(Paragraph(title, sub))
        rows = [["检查项", "状态", "级别", "说明", "耗时(ms)"]]
        for check in checks:
            rows.append([
                p(check.get("name") or check.get("id")),
                p(CHECK_STATUS_LABEL.get(check.get("status"), check.get("status"))),
                p(SEVERITY_LABEL.get(check.get("severity"), check.get("severity"))),
                p(check.get("message") or "", small_cell),
                p(check.get("duration_ms") or 0),
            ])
        table = Table(rows, colWidths=[28 * mm, 17 * mm, 15 * mm, 94 * mm, 18 * mm], repeatRows=1)
        table.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), font_name),
            ("FONTSIZE", (0, 0), (-1, -1), 6.5),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef4f2")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#d6e1de")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fafcfb")]),
        ]))
        story.extend([table, Spacer(1, 6)])

    checks_table(run.get("global_checks") or [], "全库检查")
    for table in run.get("tables") or []:
        story.append(Paragraph(f"表：{esc(table.get('name'))}　状态：{esc(RUN_STATUS_LABEL.get(table.get('status'), table.get('status')))}　源 {esc(table.get('source_rows'))} → 目标 {esc(table.get('target_rows'))}", sub))
        checks_table(table.get("checks") or [], "表级检查")

    diagnostics = run.get("diagnostics") or {}
    if diagnostics.get("events"):
        story.append(Paragraph(f"诊断事件 · Trace ID {esc(diagnostics.get('trace_id'))}", sub))
        for event in diagnostics.get("events") or []:
            story.append(Paragraph(
                f"[{esc(event.get('stage'))}/{esc(event.get('code'))}] {esc(event.get('zh'))}　{esc(event.get('en'))}",
                small_cell,
            ))
    story.append(Spacer(1, 6))
    story.append(Paragraph("本报告为只读审计输出；连接密码/Token 已脱敏，不包含在报告中。", small))
    document.build(story)
    return buffer.getvalue()
