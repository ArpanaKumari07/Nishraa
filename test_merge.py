"""Plain assert tests for Reciprocal Rank Fusion in hybrid_search.merge."""
from hybrid_search import merge


def test_job_in_both_lists_beats_single_list_top_job() -> None:
    # Job 1 is #1 in list_a only; Job 2 is #2 in list_a and #2 in list_b.
    list_a = [
        {"id": 1, "title": "Only Vector #1", "company": None, "location": None, "remote": None, "score": 0.9},
        {"id": 2, "title": "In Both #2", "company": None, "location": None, "remote": None, "score": 0.8},
    ]
    list_b = [
        {"id": 3, "title": "Only Keyword #1", "company": None, "location": None, "remote": None, "score": 0.7},
        {"id": 2, "title": "In Both #2", "company": None, "location": None, "remote": None, "score": 0.6},
    ]

    merged = merge([list_a, list_b], k=60)
    assert merged[0]["id"] == 2, f"Expected job 2 first, got {merged[0]['id']}"
    assert abs(merged[0]["score"] - (2.0 / 62)) < 1e-12
    assert abs(merged[1]["score"] - (1.0 / 61)) < 1e-12


def test_empty_and_single_list() -> None:
    assert merge([]) == []
    assert merge([[], []]) == []

    single = [{"id": 10, "title": "Solo", "company": None, "location": None, "remote": None, "score": 0.5}]
    merged = merge([single, []], k=60)
    assert [j["id"] for j in merged] == [10]
    assert abs(merged[0]["score"] - (1.0 / 61)) < 1e-12


if __name__ == "__main__":
    test_job_in_both_lists_beats_single_list_top_job()
    test_empty_and_single_list()
    print("All merge tests passed!")
