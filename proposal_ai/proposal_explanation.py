"""Transparent, bounded evidence summary for a proposal (not AI reasoning).

Only text overlap and selected sources are reported. Never claim independent
verification of repository authorship or professional qualifications.
"""
from .profile_connections import _match_terms

DEPTH_LABELS = {
    "metadata": "Project overview (saved name, language and description)",
    "readme": "README details (public documentation where available)",
    "technical": "Technical overview (public README and root file layout)",
}


def build_generation_explanation(job, profile, experiences, connected_evidence, *,
                                 include_connected=False, depth="metadata",
                                 inspected_repositories=None, technical_context="",
                                 approved_repositories=None, selection_mode="automatic"):
    """Create a compact snapshot to save with the proposal in the same transaction."""
    experiences = list(experiences)
    included = connected_evidence if include_connected else {}
    repositories = included.get("repositories", [])
    profile_text = " ".join([
        str(profile.professional_title or ""),
        str(profile.profile_summary or ""),
    ])
    experience_text = " ".join(
        " ".join(str(getattr(exp, name, "") or "") for name in (
            "job_title", "company_or_project", "tasks", "skills_used", "experience_depth"
        ))
        for exp in experiences
    )
    manual_terms = _match_terms(profile_text + " " + experience_text)
    # Distinguish actual GitHub repository summaries from user-supplied
    # LinkedIn archive/CV information and other connected identity facts.
    repository_text = " ".join(
        " ".join(str(item.get(field, "") or "") for field in
                 ("name", "description", "language"))
        for item in repositories
    )
    connected_items = included.get("profile_items", [])
    import_items = [
        item for item in connected_items
        if item.get("_source") in (
            "LinkedIn CSV export (user-uploaded)", "CV excerpts (user-uploaded)"
        )
    ]
    imported_text = " ".join(str(item.get("text", "") or "") for item in import_items)
    other_connected_text = " ".join(
        str(item.get("text", "") or "") for item in connected_items
        if item not in import_items
    )
    repository_terms = _match_terms(repository_text)
    imported_terms = _match_terms(imported_text)
    other_connected_terms = _match_terms(other_connected_text)
    technical_terms = _match_terms(technical_context if include_connected else "")
    # Prefer explicit skills and supplement with useful terms from the job
    # title. Avoid alphabetical truncation dropping the main technical skill.
    skills = sorted(_match_terms(job.skills_required))
    title = sorted(_match_terms(job.job_title))
    requested = (skills + [word for word in title if word not in skills])[:18]
    manual_matches = sorted(set(requested) & manual_terms)[:12]
    repository_matches = sorted(set(requested) & repository_terms)[:12]
    imported_matches = sorted(set(requested) & imported_terms)[:12]
    other_connected_matches = sorted(set(requested) & other_connected_terms)[:12]
    technical_matches = sorted(set(requested) & technical_terms)[:12]
    missing = sorted(set(requested) - manual_terms - repository_terms
                     - imported_terms - other_connected_terms - technical_terms)[:12]
    matched = set(manual_matches) | set(repository_matches) | set(imported_matches) | (
        set(other_connected_matches) | set(technical_matches)
    )
    # This is deliberately a cautious lexical warning, not an automated hiring score.
    warning = bool(requested and len(matched) < max(1, len(requested) // 3))
    names = [str(item.get("name", ""))[:130] for item in repositories[:6] if item.get("name")]
    approved = approved_repositories or []
    approved_names = [
        str(item.get("name", ""))[:130] for item in approved
        if item.get("name")
    ]
    included_ids = {str(item.get("id")) for item in repositories}
    excluded_names = [
        str(item.get("name", ""))[:130] for item in approved
        if str(item.get("id")) not in included_ids and item.get("name")
    ]
    inspected = [str(name)[:130] for name in (inspected_repositories or [])[:2]]
    return {
        "depth_label": DEPTH_LABELS.get(depth, DEPTH_LABELS["metadata"]),
        "manual_sources": [str(exp.job_title)[:150] for exp in experiences[:10]],
        "repository_sources": names,
        "repository_selection_mode": (
            "custom" if selection_mode == "custom" and include_connected
            else "automatic"
        ),
        "approved_repository_count": len(approved_names),
        "included_repository_count": len(repositories),
        "excluded_repository_count": len(excluded_names),
        "excluded_repository_names": excluded_names[:10],
        "context_limit_omissions": included.get("omitted_repository_count", 0),
        "inspected_repositories": inspected,
        "depth_unavailable": bool(
            include_connected and depth != "metadata" and repositories and not inspected
        ),
        "manual_matches": manual_matches,
        "repository_matches": repository_matches,
        "omitted_connected_profile_items": included.get("omitted_profile_count", 0),
        "imported_sources": [
            str(item.get("_source", ""))[:60] + ": " +
            str(item.get("title", item.get("category", "detail")))[:130]
            for item in import_items[:12]
        ],
        "imported_matches": imported_matches,
        "other_connected_matches": other_connected_matches,
        "technical_matches": technical_matches,
        "unmatched_terms": missing,
        "requirement_terms": requested,
        "warning": warning,
        "notice": (
            "The listed included repositories were present in the generator's "
            "bounded context, not verified as authored work. These are literal "
            "keyword overlaps, not proof of experience, "
            "authorship, suitability or why the model chose particular words. "
            "Review the job requirements and the generated text before submitting."
        ),
    }
