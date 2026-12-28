"""Extract a structured job-seeker Profile from a resume PDF and user wishes."""
import io
import os

from pydantic import BaseModel, Field
from pypdf import PdfReader

from common import get_llm

MIN_RESUME_CHARS = 50


class Profile(BaseModel):
    """Structured job-seeker profile extracted from resume + wishes."""

    skills: list[str]
    years_experience: float = Field(description="Total years of experience, 0 if a student")
    roles_wanted: list[str]
    locations: list[str]
    remote_only: bool
    dealbreakers: list[str] = Field(description="Things or industries the person refuses")
    summary: str = Field(description="One-sentence summary of the candidate")


def read_resume(source: str | bytes) -> str:
    """Read text from a PDF path or raw bytes; fail clearly on broken, locked, or scanned PDFs."""
    stream = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    try:
        reader = PdfReader(stream)
        if reader.is_encrypted:
            if not reader.decrypt(""):
                raise ValueError("Resume PDF is password-protected.")
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not read PDF resume ({exc.__class__.__name__}).") from exc

    text = "\n\n".join(p for p in pages if p)
    if len(text.strip()) < MIN_RESUME_CHARS:
        raise ValueError(
            "Resume text is almost empty (it may be a scanned image PDF)."
        )
    return text


def extract_profile(resume_text: str, wishes: str) -> Profile:
    """Turn resume text and user wishes into a Profile via one structured LLM call."""
    client = get_llm()
    reply = client.chat.completions.parse(
        model=os.environ["LLM_MODEL"],
        messages=[
            {
                "role": "system",
                "content": (
                    "Extract a job-seeker profile from the resume and the user's wishes. "
                    "Use only facts stated in the resume or wishes; do not invent skills or experience. "
                    "If the wishes disagree with the resume (such as roles, location, remote_only, or dealbreakers), "
                    "the wishes win. Use 0 for years_experience if the person is a student, "
                    "an empty list for missing list fields, and one clear sentence for summary."
                ),
            },
            {
                "role": "user",
                "content": f"Resume:\n{resume_text}\n\nWishes:\n{wishes}",
            },
        ],
        response_format=Profile,
    )
    profile = reply.choices[0].message.parsed
    if profile is None:
        raise RuntimeError("The model did not return a valid profile. Run it again.")
    return profile


def profile_to_query(profile: Profile) -> str:
    """Build a short search query from wanted roles and top skills."""
    parts = profile.roles_wanted[:3] + profile.skills[:6]
    return " ".join(parts).strip()
