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


def render_export(title, content, format):
    result, plan = content["calculation"], content["plan"]
    if format == "json":
        return json.dumps(content, ensure_ascii=False, indent=2), "application/json"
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
<h2>知识依据</h2>{evidence or "<p>未选择外部业务知识；口径以确认计划为准。</p>"}<details><summary>完整证据与核算记录</summary><pre>{esc(json.dumps(content, ensure_ascii=False, indent=2))}</pre></details>
<p><small>数据版本：{esc(content["dataset_version_id"])}；源文件摘要：{esc(content["source_sha256"])}</small></p></body></html>"""
    return body, "text/html"
