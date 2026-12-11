"""报告导出与页面使用同一份已验证结果，不调用模型重新写报告。"""

import csv
import html
import io
import json
from decimal import Decimal, InvalidOperation


def value_text(value, kind):
    if value is None:
        return "不适用"
    number = Decimal(str(value))
    if kind == "refund_rate":
        return f"{number * 100:,.2f}%"
    return f"{number:,.0f}" if kind == "orders" else f"{number:,.2f}"


def csv_cell(value):
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(
        ("\t", "\r", "\n")
    ):
        try:
            if not Decimal(text).is_finite():
                raise InvalidOperation
        except InvalidOperation:
            text = "'" + text
    return text


def source_query_html(content):
    snapshot = content.get("source_query")
    if snapshot is None:
        return ""
    def esc(value):
        return html.escape(str(value))
    tables = "、".join(
        f"{esc(item['schema_name'])}.{esc(item['table_name'])}"
        for item in snapshot["tables"]
    )
    return (
        "<section><h2>冻结来源查询</h2>"
        f"<p>快照：{esc(snapshot['snapshot_id'])}；创建时间：{esc(snapshot['created_at'])}</p>"
        f"<p>物理表：{tables}</p><pre>{esc(snapshot['sql'])}</pre>"
        "<p>此SQL记录对应已冻结结果，不代表报告会重新查询或实时更新。</p></section>"
    )


def render_export(title, content, format):
    result, plan = content["calculation"], content["plan"]
    if format == "json":
        return json.dumps(content, ensure_ascii=False, indent=2), "application/json"
    if content.get("analysis_kind") == "analytics":
        return render_analytics(title, content, format)
    if format == "csv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["分组", "基期", "对比期", "变化", "贡献率", "单位"])
        for group in result["groups"]:
            writer.writerow(
                [
                    csv_cell(group[key])
                    for key in (
                        "name",
                        "baseline",
                        "comparison",
                        "delta",
                        "contribution",
                    )
                ]
                + [csv_cell(result.get("unit", result["currency"]))]
            )
        return "\ufeff" + stream.getvalue(), "text/csv"
    if format != "html":
        raise ValueError("仅支持 HTML、CSV、JSON")
    def esc(value):
        return html.escape(str(value))
    kind = plan.get("metric_kind", "net_sales")
    def amount(value):
        return esc(value_text(value, kind))
    unit = esc(result.get("unit", result["currency"]))
    rows = []
    for group in result["groups"]:
        contribution = (
            "不适用"
            if group["contribution"] is None
            else esc(f"{Decimal(group['contribution']) * 100:.2f}%")
        )
        rows.append(
            f"<tr><td>{esc(group['name'])}</td><td>{amount(group['baseline'])}</td><td>{amount(group['comparison'])}</td><td>{amount(group['delta'])}</td><td>{contribution}</td></tr>"
        )
    rows = "".join(rows)
    claims = "".join(
        f"<li><span>{esc({'observation': '事实', 'hypothesis': '待验证假设', 'limitation': '限制'}.get(claim['kind'], claim['kind']))}</span> {esc(claim['text'])}</li>"
        for claim in content["analysis"]["claims"]
    )
    evidence = "".join(
        f"<section><h3>来源 {esc(item['id'])}</h3><p>{esc(item['content'])}</p><small>版本：{esc(item['version_id'])}</small></section>"
        for item in content["evidence"]
    )
    trend_rows = "".join(
        f"<tr><td>{'基期' if point['period'] == 'baseline' else '对比期'}</td><td>{esc(point['start'])}</td><td>{amount(point['value'])}</td></tr>"
        for point in result.get("trend", [])
    )
    trend = (
        "<h2>时间趋势</h2><table><thead><tr><th>期间</th><th>日期</th><th>指标值</th></tr></thead><tbody>"
        + trend_rows
        + "</tbody></table>"
        if trend_rows
        else ""
    )
    limits = "".join(f"<li>{esc(limit)}</li>" for limit in plan["limitations"])
    body = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title>
<style>body{{font:14px/1.7 system-ui,sans-serif;color:#172033;max-width:1000px;margin:40px auto;padding:0 24px}}h1{{font-size:24px}}h2{{font-size:18px;margin-top:28px}}table{{border-collapse:collapse;width:100%}}th,td{{padding:10px;text-align:right;border-bottom:1px solid #dde3eb}}th:first-child,td:first-child{{text-align:left}}th{{background:#f3f6fa}}.totals{{display:flex;gap:32px;padding:16px;background:#f3f6fa}}.totals strong{{display:block;font-size:24px}}small{{color:#526079}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}p{{white-space:pre-wrap}}@media print{{body{{margin:0;max-width:none}}details{{display:none}}}}</style></head><body>
<h1>{esc(title)}</h1><p>已通过数值检查与结论复核 · 单位：{unit}</p>
<div class="totals"><div>基期<strong>{amount(result["baseline_total"])}</strong></div><div>对比期<strong>{amount(result["comparison_total"])}</strong></div><div>变化<strong>{amount(result["delta"])}</strong></div></div>
<h2>结论与限制</h2><ul>{claims}</ul><h2>分组变化</h2><table><thead><tr><th>分组</th><th>基期</th><th>对比期</th><th>变化</th><th>贡献</th></tr></thead><tbody>{rows}</tbody></table>{trend}
<h2>统计口径</h2><p>{esc(plan["definition"])}</p><p>基期：{esc(plan["baseline"]["start"])} 至 {esc(plan["baseline"]["end"])}；对比期：{esc(plan["comparison"]["start"])} 至 {esc(plan["comparison"]["end"])}</p><ul>{limits}</ul>
{source_query_html(content)}<h2>知识依据</h2>{evidence or "<p>未选择外部业务知识；口径以确认计划为准。</p>"}<details><summary>完整证据与核算记录</summary><pre>{esc(json.dumps(content, ensure_ascii=False, indent=2))}</pre></details>
<p><small>数据版本：{esc(content["dataset_version_id"])}；源文件摘要：{esc(content["source_sha256"])}</small></p></body></html>"""
    return body, "text/html"


def render_analytics(title, content, format):
    """通用统计保留真实字段，不套用销售基期/金额布局。"""
    def flattened(value, path=""):
        if isinstance(value, dict):
            for key, item in value.items():
                yield from flattened(item, path + "/" + str(key).replace("~", "~0").replace("/", "~1"))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                yield from flattened(item, path + "/" + str(index))
        else:
            yield path, value

    fields = list(flattened(content["calculation"]))
    if format == "csv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["结果字段路径", "值"])
        writer.writerows([csv_cell(path), csv_cell(value)] for path, value in fields)
        return "\ufeff" + stream.getvalue(), "text/csv"
    if format != "html":
        raise ValueError("仅支持 HTML、CSV、JSON")
    def esc(value):
        return html.escape(str(value))
    claims = "".join(f"<li>{esc(claim['text'])}</li>" for claim in content["analysis"]["claims"])
    rows = "".join(f"<tr><td>{esc(path)}</td><td>{esc(value) if value is not None else '不适用'}</td></tr>" for path, value in fields)
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        f"<title>{esc(title)}</title><style>body{{font:14px/1.7 system-ui;max-width:1000px;margin:40px auto;padding:0 24px}}table{{width:100%;border-collapse:collapse}}td{{padding:8px;border-bottom:1px solid #ddd}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}</style></head><body>"
        f"<h1>{esc(title)}</h1><p>通用数据分析 · 已通过有限程序检查及结论复核</p><h2>结论</h2><ul>{claims}</ul>"
        f"<h2>确认参数</h2><pre>{esc(json.dumps(content['plan'], ensure_ascii=False, indent=2))}</pre>"
        f"{source_query_html(content)}"
        f"<h2>实际统计与限制</h2><table>{rows}</table><h2>程序校验覆盖</h2><pre>{esc(json.dumps(content['validation'], ensure_ascii=False, indent=2))}</pre>"
        f"<details><summary>完整证据</summary><pre>{esc(json.dumps(content, ensure_ascii=False, indent=2))}</pre></details></body></html>",
        "text/html",
    )
