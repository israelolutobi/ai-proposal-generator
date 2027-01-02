"""Bounded, user-supplied professional import. No scraping or AI calls.

Parse only allowlisted fields from selected LinkedIn CSV exports; never read
Connections, messages, emails, ads, or other private archive categories.
Uploaded bytes are not retained. All resulting facts need explicit selection.
"""
import csv
import hashlib
import io
import re

from django.core.exceptions import ValidationError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_FILE_BYTES = 750_000
MAX_TOTAL_BYTES = 1_500_000
MAX_FILES = 6
MAX_FACTS = 40
MAX_TEXT = 620
MAX_CV_CHARACTERS = 12_000
MAX_PDF_BYTES = 1_500_000
MAX_PDF_PAGES = 8

ALLOWED_CSV = {
    "positions.csv": "experience",
    "education.csv": "education",
    "skills.csv": "skill",
    "certifications.csv": "certification",
    "projects.csv": "project",
    "profile.csv": "profile",
}


def _clean(text, limit=260):
    return " ".join(str(text or "").replace("\x00", "").split())[:limit]


def _field(row, *names, limit=260):
    for name in names:
        value = row.get(name)
        if isinstance(value, str) and value.strip():
            return _clean(value, limit)
    return ""


def _fact(category, title, body):
    title = _clean(title, 150)
    body = _clean(body, MAX_TEXT)
    if not title or not body:
        return None
    identifier = hashlib.sha256(
        (category + "\x00" + title + "\x00" + body).encode("utf-8")
    ).hexdigest()[:24]
    return {
        "id": "import:" + identifier,
        "kind": "profile",
        "category": category,
        "title": title,
        "text": body,
    }


def _row_fact(kind, row):
    if kind == "experience":
        title = _field(row, "title", "position", "jobtitle", "role")
        company = _field(row, "companyname", "company", "organization")
        description = _field(row, "description", "summary", limit=360)
        start = _field(row, "startedon", "startdate", "from", limit=60)
        end = _field(row, "finishedon", "enddate", "to", limit=60)
        if not title:
            return None
        parts = ["Role: " + title]
        if company:
            parts.append("Company: " + company)
        if start or end:
            parts.append("Dates: " + (start or "unspecified") + " to " + (end or "present"))
        if description:
            parts.append("User-provided description: " + description)
        return _fact(kind, "Experience · " + title, ". ".join(parts))
    if kind == "skill":
        name = _field(row, "name", "skill", "skillname")
        return _fact(kind, "Skill · " + name, "LinkedIn-listed skill: " + name) if name else None
    if kind == "education":
        school = _field(row, "schoolname", "school", "institution")
        degree = _field(row, "degree", "degreename")
        field = _field(row, "fieldofstudy", "field", "major")
        if not (school or degree):
            return None
        parts = ["Education: " + ", ".join(v for v in (degree, field, school) if v)]
        dates = [_field(row, "startdate", "startedon", limit=60),
                 _field(row, "enddate", "finishedon", limit=60)]
        if any(dates):
            parts.append("Dates: " + " to ".join(v or "unspecified" for v in dates))
        return _fact(kind, "Education · " + (degree or school), ". ".join(parts))
    if kind == "certification":
        name = _field(row, "name", "certification", "title")
        if not name:
            return None
        organisation = _field(row, "authority", "organization", "issuingorganization")
        return _fact(kind, "Certification · " + name,
                     "Certification: " + name + ("; Issuer: " + organisation if organisation else ""))
    if kind == "project":
        title = _field(row, "title", "name", "projectname")
        if not title:
            return None
        desc = _field(row, "description", "summary", limit=360)
        return _fact(kind, "Project · " + title, "Project: " + title +
                     (". Description: " + desc if desc else ""))
    # Profile file is deliberately limited to headline/summary and never
    # imports any name, email, phone number, date of birth or address fields.
    headline = _field(row, "headline", limit=200)
    about = _field(row, "summary", "about", limit=460)
    if headline or about:
        return _fact("profile", "LinkedIn headline and summary",
                     "; ".join(v for v in (("Headline: " + headline) if headline else "",
                                             ("Summary: " + about) if about else "") if v))
    return None


def parse_linkedin_csv_files(files):
    """Parse 1–6 explicit CSV files. Reject whole archives and unknown categories."""
    if not files or len(files) > MAX_FILES:
        raise ValidationError("Choose between one and six individual LinkedIn CSV files.")
    total = 0
    results = []
    seen_names = set()
    seen_facts = set()
    for upload in files:
        filename = str(upload.name or "")
        if "/" in filename or "\\" in filename:
            raise ValidationError("Choose individual CSV files without folder paths.")
        name = filename.lower()
        if name not in ALLOWED_CSV or name in seen_names:
            raise ValidationError(
                "Only one of each Profile.csv, Positions.csv, Education.csv, "
                "Skills.csv, Certifications.csv or Projects.csv is accepted. "
                "Do not upload a complete LinkedIn archive."
            )
        seen_names.add(name)
        if upload.size > MAX_FILE_BYTES:
            raise ValidationError("Each CSV file must be smaller than 750 KB.")
        total += upload.size
        if total > MAX_TOTAL_BYTES:
            raise ValidationError("The combined CSV files are too large.")
        try:
            data = upload.read(MAX_FILE_BYTES + 1).decode("utf-8-sig")
        except (UnicodeDecodeError, ValueError):
            raise ValidationError("LinkedIn CSV files must contain UTF-8 text.") from None
        if len(data.encode("utf-8")) > MAX_FILE_BYTES:
            raise ValidationError("CSV exceeds the file size limit.")
        try:
            reader = csv.DictReader(io.StringIO(data, newline=""))
            if not reader.fieldnames or len(reader.fieldnames) > 40:
                raise ValidationError("This CSV does not have a recognised header.")
            def normalise(name):
                return re.sub(r"[^a-z0-9]", "", str(name or "").lower())
            for row in reader:
                if None in row:  # More values than column headers, malformed CSV.
                    raise ValidationError("Malformed CSV row encountered.")
                fields = {
                    normalise(column): value
                    for column, value in row.items()
                    if column is not None and isinstance(value, str)
                }
                fact = _row_fact(ALLOWED_CSV[name], fields)
                if fact and fact["id"] not in seen_facts:
                    results.append(fact)
                    seen_facts.add(fact["id"])
                if len(results) > MAX_FACTS:
                    raise ValidationError(
                        "More than 40 professional details found. Import fewer CSV files at once."
                    )
        except (csv.Error, OverflowError):
            raise ValidationError("Unable to parse the selected LinkedIn CSV.") from None
    if not results:
        raise ValidationError(
            "No supported professional facts were found. Check that the exports "
            "contain titles, skills, education or certification fields."
        )
    return results


def parse_cv_text(text):
    """Preview CV paragraphs as source-labelled excerpts, never inferred facts."""
    if not isinstance(text, str):
        raise ValidationError("Provide a text CV.")
    content = text.strip()
    if not content or len(content) > MAX_CV_CHARACTERS:
        raise ValidationError("Paste a CV containing 1 to 12,000 characters.")
    if "\x00" in content:
        raise ValidationError("CV contains invalid characters.")
    # Double-newline paragraphs are reviewable. Preserve no untrusted HTML.
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", content) if part.strip()]
    if len(paragraphs) == 1:
        # Single-line uploads can still provide distinct entries for review.
        paragraphs = [part.strip() for part in content.splitlines() if part.strip()]
    results = []
    for paragraph in paragraphs:
        while paragraph:
            # Leave space for the provenance prefix; otherwise _fact would
            # truncate the end of each chunk, losing words between excerpts.
            chunk = paragraph[:520]
            paragraph = paragraph[520:]
            item = _fact("cv_excerpt", "CV excerpt " + str(len(results) + 1),
                         "User-provided CV excerpt: " + chunk)
            if item:
                results.append(item)
            if len(results) > MAX_FACTS:
                raise ValidationError(
                    "The CV has too many excerpts for review. Paste a shorter relevant section."
                )
    if not results:
        raise ValidationError("No readable CV text was found.")
    return results


def parse_profile_pdf(upload):
    """Text-only PDF extraction for member-supplied profile/CV files.

    PDF content is untrusted. Bound input size, page count, extracted text
    and reject encrypted/image-only documents. No OCR, no network, no AI call
    and no original PDF is retained. This dev-only feature needs further
    hostile-file testing before any production rollout.
    """
    name = str(getattr(upload, "name", "") or "")
    if not name.lower().endswith(".pdf"):
        raise ValidationError("Choose a PDF file.")
    if upload.size < 5 or upload.size > MAX_PDF_BYTES:
        raise ValidationError("PDF must be smaller than 1.5 MB.")
    data = upload.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES or not data.startswith(b"%PDF-"):
        raise ValidationError("This is not a valid supported PDF file.")
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ValidationError("Password-protected PDFs cannot be imported.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ValidationError("PDF has too many pages (maximum eight).")
        text = []
        for page in reader.pages:
            # pypdf can decode large document content; reject up front when
            # its compressed stream exceeds limits before text extraction.
            contents = page.get_contents()
            stream_length = len(contents.get_data()) if contents else 0
            if stream_length > 800_000:
                raise ValidationError("PDF page content is too large to extract safely.")
            value = page.extract_text() or ""
            if sum(len(v) for v in text) + len(value) > MAX_CV_CHARACTERS:
                raise ValidationError("Extracted text exceeds the 12,000-character limit.")
            text.append(value)
    except ValidationError:
        raise
    except (PdfReadError, ValueError, TypeError, KeyError, IndexError, RecursionError, MemoryError):
        raise ValidationError("Could not read this PDF. Try pasting your profile text instead.") from None
    full_text = "\n\n".join(text).strip()
    if not full_text:
        raise ValidationError(
            "This PDF has no selectable text. Copy profile text manually; "
            "scanned/image-based PDFs are not supported."
        )
    return parse_cv_text(full_text)
