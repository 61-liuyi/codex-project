from __future__ import annotations


def compare(value, operator: str, threshold) -> bool:
    try:
        if operator == "between":
            low, high = threshold
            return low <= value <= high
        if operator == "not_between":
            low, high = threshold
            return not (low <= value <= high)
        left = float(value)
        right = float(threshold)
    except Exception:
        left = str(value)
        right = str(threshold)
    if operator == ">":
        return left > right
    if operator == ">=":
        return left >= right
    if operator == "<":
        return left < right
    if operator == "<=":
        return left <= right
    if operator == "==":
        return left == right
    if operator == "!=":
        return left != right
    return False


class AlertRuleEngine:
    def evaluate(self, metrics: dict, rules: list[dict]) -> list[dict]:
        alerts = []
        for rule in rules:
            if not rule.get("enabled", True):
                continue
            metric = rule.get("metric")
            if metric not in metrics:
                continue
            if not compare(metrics.get(metric), rule.get("operator", ">="), rule.get("threshold")):
                continue
            ok_extra = True
            for cond in rule.get("extra_conditions") or []:
                if not compare(metrics.get(cond.get("metric")), cond.get("operator", ">="), cond.get("threshold")):
                    ok_extra = False
                    break
            if ok_extra:
                alerts.append({"rule": rule, "metrics": metrics})
        return alerts

