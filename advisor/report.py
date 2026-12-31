"""Builds the structured report and a short text version of it."""

from dataclasses import asdict

from .models import Session


def _status(session: Session) -> str:
    if session.review:
        return session.review.status
    if session.error:
        return "failed"
    return "no_review_required"


def build_report(session: Session) -> dict:
    client, metrics, profile = session.financials, session.metrics, session.profile
    dismissed = set(session.review.dismissed) if session.review else set()
    rejected = session.review is not None and session.review.status == "rejected"

    change = None
    if metrics and session.previous_net_worth is not None:
        change = round(metrics.net_worth - session.previous_net_worth, 2)

    return {
        "run_id": session.run_id,
        "status": _status(session),
        "error": session.error,
        "client": {
            "id": session.client_id,
            "name": client.name if client else None,
            "data_as_of": client.as_of.isoformat() if client else None,
            "risk_profile": profile.risk_profile if profile else None,
            "goals": list(profile.goals) if profile else [],
            "crm_source": session.profile_source,
        },
        "metrics": asdict(metrics) if metrics else None,
        "net_worth_change_since_last_run": change,
        "findings": [{"key": f.key, **asdict(f)} for f in session.findings],
        # Findings always stay visible. Only what the reviewer accepted is recommended.
        "recommendations": [] if rejected else [
            asdict(r) for r in session.recommendations if r.finding_key not in dismissed
        ],
        "review": {
            "reasons": session.review_reasons,
            "decision": asdict(session.review) if session.review else None,
        },
        "warnings": session.warnings,
        "steps": session.steps,
    }


def format_report(report: dict) -> str:
    client = report["client"]
    lines = [f"\n{client['id']}  {client['name'] or 'unknown client'}  [{report['status']}]"]
    if report["error"]:
        lines.append(f"  error: {report['error']}")
    if metrics := report["metrics"]:
        months = metrics["liquidity_months"]
        lines.append(
            f"  net worth ${metrics['net_worth']:,.0f} | "
            f"cash covers {'unknown' if months is None else months} months | "
            f"risk profile {client['risk_profile'] or 'unknown'} (CRM: {client['crm_source']})"
        )
    history = {f["key"]: f["history"] for f in report["findings"]}
    for rec in report["recommendations"]:
        lines.append(f"  [{rec['priority']}] {rec['action']}")
        lines.append(f"      {rec['rationale']} ({history[rec['finding_key']]})")
    if metrics and not report["findings"]:
        lines.append("  No findings.")
    lines += [f"  warning: {warning}" for warning in report["warnings"]]
    return "\n".join(lines)
