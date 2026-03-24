from collections import Counter, defaultdict
from ....agents.state import HRAuditState


def aggregate_node(state: HRAuditState) -> dict:
    """
    Pure Python aggregation — no LLM, no DB.
    Prepares structured data for the LLM report writer.

    Stores aggregated data in state["_aggregated"] — a temp field
    that only exists within this pipeline run (not persisted).
    """
    results = state.get("audit_results", [])

    # Overall status counts
    status_counts = Counter(r["status"] for r in results)

    # Per-employee breakdown
    emp_data = defaultdict(lambda: {
        "emp_name": "",
        "PASS": 0,
        "FAIL": 0,
        "WARN": 0,
        "issues": [],
    })

    for r in results:
        emp_id = r["emp_id"]
        emp_data[emp_id]["emp_name"]  = r.get("emp_name", "")
        emp_data[emp_id][r["status"]] += 1

        # Collect non-PASS items for the report
        if r["status"] in ("FAIL", "WARN"):
            emp_data[emp_id]["issues"].append({
                "rule_key": r["rule_key"],
                "status":   r["status"],
                "message":  r.get("message", ""),
            })

    # Build employees_with_issues list — these go to the LLM
    employees_with_issues = [
        {
            "emp_id":    emp_id,
            "emp_name":  data["emp_name"],
            "fail_count": data["FAIL"],
            "warn_count": data["WARN"],
            "pass_count": data["PASS"],
            "issues":    data["issues"],
        }
        for emp_id, data in emp_data.items()
        if data["FAIL"] > 0 or data["WARN"] > 0
    ]

    # Sort by severity: most failures first
    employees_with_issues.sort(key=lambda e: (e["fail_count"], e["warn_count"]), reverse=True)

    aggregated = {
        "total_employees":      len(emp_data),
        "pass_count":           status_counts.get("PASS", 0),
        "fail_count":           status_counts.get("FAIL", 0),
        "warn_count":           status_counts.get("WARN", 0),
        "employees_with_issues": employees_with_issues,
        "clean_employees":      len(emp_data) - len(employees_with_issues),
    }

    # Attach to state — will be consumed by write_report_node
    return {
        **state,
        "_aggregated":  aggregated,
        "current_node": "aggregate",
    }
