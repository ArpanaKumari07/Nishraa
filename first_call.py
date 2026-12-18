"""Step 2: turn messy text into clean JSON with an LLM."""
import os

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from common import get_llm

load_dotenv()


class Profile(BaseModel):
    """The exact shape we want back. The LLM must fill these fields."""

    skills: list[str]
    roles_wanted: list[str]
    remote_only: bool
    dealbreakers: list[str] = Field(description="Things the person refuses")


client = get_llm()


def extract_profile(text: str) -> Profile:
    reply = client.chat.completions.parse(
        model=os.environ["LLM_MODEL"],
        messages=[
            {
                "role": "system",
                "content": "Extract a job seeker profile. Use only what the text says. "
                "If something is missing, use an empty list or false.",
            },
            {"role": "user", "content": text},
        ],
        response_format=Profile,
    )
    profile = reply.choices[0].message.parsed
    if profile is None:
        raise RuntimeError("The model did not return a valid profile. Run it again.")
    return profile


if __name__ == "__main__":
    text = (
        "2nd year CS student. I know Python, SQL and React. "
        "Looking for a backend or AI internship, remote only. No fintech please."
    )
    print(extract_profile(text).model_dump_json(indent=2))
