from datetime import date
from pathlib import Path

import pandas as pd

from .calculator import format_currency, format_percent

REPORTS_DIR = Path(__file__).parent.parent / "reports"


def build_report_data(
    rate_data: dict,
    scenario_a: dict,
    scenario_b: dict,
    analysis: dict,
    history: pd.Series,
    run_date: str = "",
    scenario_remaining: dict | None = None,
    scenario_b15: dict | None = None,
    rate_15: dict | None = None,
) -> dict:
    run_date = run_date or date.today().isoformat()
    week_high = float(history.max()) if not history.empty else None
    week_low = float(history.min()) if not history.empty else None
    return {
        "run_date": run_date,
        "rate_data": rate_data,
        "scenario_a": scenario_a,
        "scenario_remaining": scenario_remaining,
        "scenario_b": scenario_b,
        "scenario_b15": scenario_b15,
        "rate_15": rate_15,
        "analysis": analysis,
        "week_high": week_high,
        "week_low": week_low,
    }


def print_console_report(report_data: dict) -> None:
    d = report_data
    a = d["scenario_a"]
    r = d.get("scenario_remaining")
    b = d["scenario_b"]
    analysis = d["analysis"]
    rate = d["rate_data"]

    sep = "=" * 60
    print(sep)
    print(f"  MORTGAGE REFINANCE WATCHDOG — {d['run_date']}")
    print(sep)

    print(f"\nData Source : {rate['source']}")
    print(f"Rate Date   : {rate['date']}")
    print(f"Current Rate: {rate['rate']}%  (30-yr fixed, national avg)")
    if d.get("rate_15"):
        print(f"15-yr Rate  : {d['rate_15']['rate']}%  (15-yr fixed, national avg)")

    if d["week_high"] is not None:
        print(
            f"52-Wk Range : {d['week_low']:.2f}% — {d['week_high']:.2f}%"
        )

    print(f"\n{'─' * 60}")
    print(f"  SCENARIO COMPARISON")
    print(f"{'─' * 60}")
    # The terminal has room for metrics down and scenarios across.
    scenarios = _scenario_rows(a, b, r, d.get("scenario_b15"))
    col_w = 20
    val_w = 19
    short = {"Current Loan (remaining)": "Remaining"}
    names = [short.get(n, n.replace("Refinanced", "Refi")) for n, _ in scenarios]
    print(f"  {'Metric':<{col_w}}" + "".join(f" {n:>{val_w}}" for n in names))
    print(f"  {'─' * col_w}" + f" {'─' * val_w}" * len(names))
    for i, label in enumerate(METRICS):
        print(f"  {label:<{col_w}}" + "".join(f" {vals[i]:>{val_w}}" for _, vals in scenarios))

    if r is not None:
        print(
            f"\n  Principal-only payments to date: "
            f"{format_currency(r['extra_principal_paid'])} — interest saved: "
            f"{format_currency(r['interest_saved'])}"
        )

    print(f"\n{'─' * 60}")
    print(f"  BREAK-EVEN ANALYSIS")
    print(f"{'─' * 60}")
    be = analysis["break_even_months"]
    print(f"  Monthly savings  : {format_currency(analysis['monthly_savings'])}")
    if be == float("inf"):
        print(f"  Break-even       : N/A (no savings)")
    else:
        print(f"  Break-even       : {be:.1f} months ({be / 12:.1f} years)")
    print(f"  Lifetime savings : {format_currency(analysis['lifetime_savings'])}")

    print(f"\n{'─' * 60}")
    verdict = "✅  ALERT: REFINANCE NOW" if analysis["should_alert"] else "⏳  NOT YET: RATES TOO HIGH"
    print(f"  RECOMMENDATION: {verdict}")
    print(f"{'─' * 60}")
    print(f"  {analysis['reason']}")
    print(sep + "\n")


def render_markdown(report_data: dict) -> str:
    d = report_data
    a = d["scenario_a"]
    r = d.get("scenario_remaining")
    b = d["scenario_b"]
    analysis = d["analysis"]
    rate = d["rate_data"]
    be = analysis["break_even_months"]

    verdict = "✅ ALERT: REFINANCE NOW" if analysis["should_alert"] else "⏳ NOT YET: RATES TOO HIGH"

    lines = [
        f"# Mortgage Refinance Watchdog Report",
        f"",
        f"**Run date:** {d['run_date']}  ",
        f"**Data source:** {rate['source']}  ",
        f"**Rate observation date:** {rate['date']}  ",
        f"**Current 30-yr fixed rate:** {rate['rate']}%" + ("  " if d.get("rate_15") else ""),
    ]
    if d.get("rate_15"):
        lines.append(f"**Current 15-yr fixed rate:** {d['rate_15']['rate']}%")
    lines.append("")

    if d["week_high"] is not None:
        lines += [
            f"**52-week range:** {d['week_low']:.2f}% – {d['week_high']:.2f}%",
            f"",
        ]

    lines += [
        f"---",
        f"",
        f"## Scenario Comparison",
        f"",
    ]
    # One row per scenario, metrics across.
    lines += [
        "| Scenario | " + " | ".join(METRICS) + " |",
        "|---" * (len(METRICS) + 1) + "|",
    ]
    for name, values in _scenario_rows(a, b, r, d.get("scenario_b15")):
        lines.append(f"| {name} | " + " | ".join(values) + " |")
    if r is not None:
        lines += [
            f"",
            f"*Principal-only payments to date: "
            f"{format_currency(r['extra_principal_paid'])} — interest saved: "
            f"{format_currency(r['interest_saved'])}*",
        ]

    lines += [
        f"",
        f"---",
        f"",
        f"## Break-Even Analysis",
        f"",
        f"```",
        f"monthly_savings    = {format_currency(analysis['monthly_savings'])}",
    ]
    if be == float("inf"):
        lines.append("break_even_months  = N/A (no monthly savings)")
    else:
        lines += [
            f"break_even_months  = {format_currency(b['closing_costs'])} ÷ "
            f"{format_currency(analysis['monthly_savings'])}/mo = {be:.1f} months",
        ]
    lines += [
        f"lifetime_savings   = {format_currency(analysis['lifetime_savings'])}",
        f"```",
        f"",
        f"---",
        f"",
        f"## Recommendation",
        f"",
        f"### {verdict}",
        f"",
        f"{analysis['reason']}",
        f"",
    ]

    return "\n".join(lines)


def save_report(markdown: str, run_date: str = "") -> Path:
    run_date = run_date or date.today().isoformat()
    REPORTS_DIR.mkdir(exist_ok=True)
    timestamped = REPORTS_DIR / f"report_{run_date}.md"
    timestamped.write_text(markdown, encoding="utf-8")
    latest = REPORTS_DIR / "latest.md"
    latest.write_text(markdown, encoding="utf-8")
    return timestamped


METRICS = [
    "Loan Balance",
    "Interest Rate",
    "Term",
    "Monthly Payment",
    "Total Interest",
    "Closing Costs",
    "Total Cost",
]


def _term(s: dict) -> str:
    months = s["term_months"]
    return f"{months // 12} yr" if months % 12 == 0 else f"{months / 12:.1f} yr ({months} mo)"


def _dollars(value: float) -> str:
    """Whole dollars: the table has eight columns and cents add nothing to lifetime totals."""
    return format_currency(round(value)).removesuffix(".00")


def _refi_name(s: dict) -> str:
    months = s["term_months"]
    return f"Refinanced ({months // 12}-yr fixed)" if months % 12 == 0 else f"Refinanced ({months}-mo fixed)"


def _scenario_rows(a: dict, b: dict, r: dict | None = None, b15: dict | None = None) -> list[tuple]:
    """(scenario name, values in METRICS order), in display order: current loan,
    current loan as it stands today (if known), refinanced at the configured term,
    refinanced at 15 years (if a 15-year rate was available)."""
    rows = [("Current Loan", [
        _dollars(a["balance"]),
        format_percent(a["annual_rate"]),
        _term(a),
        _dollars(a["monthly_payment"]),
        _dollars(a["total_interest"]),
        "—",
        _dollars(a["balance"] + a["total_interest"]),
    ])]
    if r is not None:
        rows.append(("Current Loan (remaining)", [
            _dollars(r["balance"]),
            format_percent(r["annual_rate"]),
            _term(r),
            _dollars(r["monthly_payment"]),
            _dollars(r["total_interest"]),
            "—",
            _dollars(r["total_cost"]),
        ]))
    for refi in (b, b15):
        if refi is None:
            continue
        rows.append((_refi_name(refi), [
            _dollars(refi["balance"]),
            format_percent(refi["annual_rate"]),
            _term(refi),
            _dollars(refi["monthly_payment"]),
            _dollars(refi["total_interest"]),
            _dollars(refi["closing_costs"]),
            _dollars(refi["balance"] + refi["total_cost"]),
        ]))
    return rows
