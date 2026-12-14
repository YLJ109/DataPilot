"""Pure claim-format checks shared by structured output and publication checks."""

import re


def claim_format_issues(text, kind, result_refs):
    placeholders = re.findall(r"\{\{([^{}]+)\}\}", text)
    remaining = re.sub(r"\{\{[^{}]+\}\}", "", text)
    issues = []
    if kind == "observation" and re.search(r"\d", remaining):
        issues.append("的数字必须使用结果字段占位符")
    if not set(placeholders) <= set(result_refs):
        issues.append("的数字占位符缺少引用")
    if kind == "observation" and not result_refs:
        issues.append("缺少计算引用")
    return issues
