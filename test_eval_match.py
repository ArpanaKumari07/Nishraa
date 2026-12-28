"""Hand-checkable unit tests for precision@5, nDCG@5, and precision of returned."""
import math

from eval_match import best_possible_p5, ndcg_at_5, precision_at_5, summarize_slice


def test_hand_checked_metrics() -> None:
    # Profile A has 2 good jobs: {10, 20}.
    # Vector returns [10, 99, 20, 98, 97] -> 2/5 = 0.40; DCG = 1/log2(2) + 1/log2(4) = 1.0 + 0.5 = 1.5
    # IDCG for 2 good jobs = 1/log2(2) + 1/log2(3) = 1.0 + 0.63092975...
    good_a = {10, 20}
    vec_a = [10, 99, 20, 98, 97]
    assert abs(precision_at_5(vec_a, good_a) - 0.4) < 1e-12
    expected_ndcg = (1.0 + 0.5) / (1.0 + 1.0 / math.log2(3))
    assert abs(ndcg_at_5(vec_a, good_a) - expected_ndcg) < 1e-12

    # Hybrid+AI returns only 2 jobs: [20, 10] (both good) -> precision@5 = 2/5 = 0.40 (divides by 5!), nDCG = 1.0
    ai_a = [20, 10]
    assert abs(precision_at_5(ai_a, good_a) - 0.4) < 1e-12
    assert abs(ndcg_at_5(ai_a, good_a) - 1.0) < 1e-12

    # Profile B has 0 good jobs -> nDCG = 0.0, AI returns 0 jobs -> no ZeroDivisionError.
    good_b: set[int] = set()
    assert ndcg_at_5([1, 2, 3], good_b) == 0.0
    assert precision_at_5([], good_b) == 0.0

    profiles = {
        "A": {"good_ids": good_a, "vector": vec_a, "hybrid": [10, 99], "hybrid_ai": ai_a},
        "B": {"good_ids": good_b, "vector": [1, 2, 3, 4, 5], "hybrid": [1, 2], "hybrid_ai": []},
    }
    rows = {r["version"]: r for r in summarize_slice(profiles)}
    # Vector: (2/5 + 0/5)/2 = 0.2; total good returned = 2, total returned = 10 -> 0.2
    assert abs(rows["Vector only"]["precision_at_5"] - 0.2) < 1e-12
    assert abs(rows["Vector only"]["precision_of_returned"] - 0.2) < 1e-12
    # Hybrid+AI: (2/5 + 0/5)/2 = 0.2; avg_returned = (2+0)/2 = 1.0; precision_of_returned = 2/2 = 1.0
    assert abs(rows["Hybrid + AI"]["avg_returned"] - 1.0) < 1e-12
    assert abs(rows["Hybrid + AI"]["precision_of_returned"] - 1.0) < 1e-12

    total_good, ceiling = best_possible_p5(profiles)
    assert total_good == 2
    assert abs(ceiling - 0.2) < 1e-12  # (2/5 + 0/5) / 2 = 0.2


if __name__ == "__main__":
    test_hand_checked_metrics()
    print("All eval_match math tests passed!")
