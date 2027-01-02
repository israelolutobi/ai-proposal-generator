"""Explicit opt-in LinkedIn CSV and CV text import into the Profile Library.

Only validated, user-reviewed facts are stored; raw files are not kept.
No AI requests, LinkedIn scraping, ZIP intake or automatic source approval.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django.db import transaction
from django.core.exceptions import ValidationError

from .models import ConnectedProfile, FreelancerProfile
from .professional_import import MAX_CV_CHARACTERS, parse_cv_text, parse_linkedin_csv_files, parse_profile_pdf
from .profile_connections import resume_application_url

PREVIEW_KEY = "proposalq_professional_import_preview"
SOURCE_LABELS = {
    "linkedin_export": "LinkedIn professional CSV export",
    "cv_import": "Professional profile / CV excerpts",
}


def _enabled():
    if not (getattr(settings, "PROFILE_CONNECTIONS_ENABLED", False)
            and getattr(settings, "PROFESSIONAL_IMPORT_ENABLED", False)):
        raise Http404


@login_required
@require_http_methods(["GET", "POST"])
def import_professional(request):
    _enabled()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "cancel":
            request.session.pop(PREVIEW_KEY, None)
            messages.info(request, "The temporary import preview was discarded.")
            return redirect("professional_import")

        if action == "preview":
            # Replacing a preview never silently saves the previous one.
            request.session.pop(PREVIEW_KEY, None)
            source = request.POST.get("source")
            try:
                if source == "linkedin_export":
                    files = request.FILES.getlist("csv_files")
                    facts = parse_linkedin_csv_files(files)
                elif source == "cv_import":
                    raw = request.POST.get("cv_text", "")
                    upload = request.FILES.get("cv_file")
                    if upload and raw.strip():
                        raise ValidationError("Choose either a text CV file or pasted CV text.")
                    if upload and str(upload.name or "").lower().endswith(".pdf"):
                        # Local, bounded text extraction, no provider API or AI.
                        facts = parse_profile_pdf(upload)
                    else:
                        if upload:
                            if not str(upload.name or "").lower().endswith(".txt"):
                                raise ValidationError("Choose a text-based PDF or plain UTF-8 .txt file.")
                            if upload.size > MAX_CV_CHARACTERS * 4:
                                raise ValidationError("CV text file is too large.")
                            try:
                                raw = upload.read(MAX_CV_CHARACTERS * 4 + 1).decode("utf-8-sig")
                            except (UnicodeDecodeError, ValueError):
                                raise ValidationError("CV file must be UTF-8 plain text.") from None
                        facts = parse_cv_text(raw)
                else:
                    raise ValidationError("Choose a supported professional import type.")
            except ValidationError as error:
                # Safe parser diagnostics never include uploaded content.
                messages.error(request, " ".join(error.messages))
            else:
                request.session[PREVIEW_KEY] = {"source": source, "facts": facts}
                messages.success(
                    request,
                    "Preview prepared. Nothing has been saved to your Profile Library. "
                    "Review the details and tick only the items you approve."
                )
                return redirect("professional_import")

        elif action == "save":
            preview = request.session.get(PREVIEW_KEY)
            if not isinstance(preview, dict) or preview.get("source") not in SOURCE_LABELS:
                messages.error(request, "Import preview expired. Upload your source again.")
            else:
                facts = preview.get("facts")
                chosen = request.POST.getlist("selected_facts")
                if (not isinstance(facts, list) or len(facts) > 40
                        or len(chosen) > 40):
                    messages.error(request, "Invalid preview selection. Upload the source again.")
                else:
                    allowed = {
                        item.get("id") for item in facts if isinstance(item, dict)
                        and isinstance(item.get("id"), str)
                    }
                    if not chosen:
                        messages.error(request, "Select at least one fact to save, or cancel the import.")
                    elif len(set(chosen)) != len(chosen) or not set(chosen).issubset(allowed):
                        messages.error(request, "Invalid selection. Nothing was saved.")
                    else:
                        source = preview["source"]
                        selected = [item["id"] for item in facts if item["id"] in set(chosen)]
                        with transaction.atomic():
                            ConnectedProfile.objects.update_or_create(
                                user=request.user, provider=source,
                                defaults={
                                    "provider_user_id": "user-upload",
                                    "display_name": SOURCE_LABELS[source],
                                    "facts": facts, "selected_ids": selected,
                                    "include_in_proposals": True,
                                },
                            )
                            FreelancerProfile.objects.get_or_create(
                                user=request.user,
                                defaults={"professional_title": "Freelancer",
                                          "profile_summary": ""},
                            )
                        request.session.pop(PREVIEW_KEY, None)
                        messages.success(
                            request, "Saved your selected professional details. "
                            "Only those selected items are available as optional proposal context."
                        )
                        return redirect("profile_library")
        else:
            messages.error(request, "Unsupported import action.")

    saved = request.session.get(PREVIEW_KEY)
    preview = saved if isinstance(saved, dict) and saved.get("source") in SOURCE_LABELS else None
    return render(request, "professional_import.html", {
        "preview": preview,
        "preview_source": SOURCE_LABELS.get(preview["source"], "") if preview else "",
        "return_to_application_url": resume_application_url(request),
        "existing_linkedin_export": ConnectedProfile.objects.filter(
            user=request.user, provider="linkedin_export"
        ).exists(),
        "existing_cv": ConnectedProfile.objects.filter(
            user=request.user, provider="cv_import"
        ).exists(),
    })
