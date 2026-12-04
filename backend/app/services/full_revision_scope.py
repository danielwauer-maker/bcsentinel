"""Internal preparation for revision reports; not provenance or authorization."""
from sqlalchemy import select

from app.assessment_scope_models import AssessmentScopeSnapshot
from app.models import Scan
from app.services.assessment_scope_service import included_module_codes
from app.services.full_category_projection import resolve_standard_module
from app.services.scan_company_service import canonical_company_id


def load_revision_scope(db, tenant, scan_id: str, scope_id: int):
    """Load exactly the requested confirmed snapshot and verify its ownership."""
    scan = db.scalar(select(Scan).where(Scan.scan_id == scan_id, Scan.tenant_id == tenant.tenant_id))
    scope = db.scalar(select(AssessmentScopeSnapshot).where(
        AssessmentScopeSnapshot.id == scope_id,
        AssessmentScopeSnapshot.scan_id == scan_id,
        AssessmentScopeSnapshot.tenant_id == tenant.tenant_id,
    ))
    if scan is None or scope is None or scope.state != "confirmed" or scope.confirmed_at_utc is None:
        raise ValueError("Confirmed scope binding unavailable")
    try:
        if canonical_company_id(scan.bc_company_id) != canonical_company_id(tenant.bc_company_id):
            raise ValueError("Company binding mismatch")
    except (TypeError, AttributeError) as exc:
        raise ValueError("Company binding unavailable") from exc
    return scan, scope


def select_revision_findings(scope, raw_issues):
    """Resolve catalog pairs and scope membership; no authenticity claim."""
    included = included_module_codes(scope)
    seen = set()
    selected = []
    for issue in raw_issues:
        if issue.code in seen:
            raise ValueError("Ambiguous duplicate issue code")
        seen.add(issue.code)
        module = resolve_standard_module(issue.code, issue.category)
        if module is not None and module in included:
            selected.append((issue, module))
    return selected
