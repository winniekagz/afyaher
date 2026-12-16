import pytest

from evals.metrics import QueryOutcome, recall_at_k, reciprocal_rank, summarise


def test_recall_at_k_counts_relevant_within_cutoff():
    ranking = ["a", "b", "c", "d"]
    assert recall_at_k(ranking, ["c"], 1) == 0.0
    assert recall_at_k(ranking, ["c"], 3) == 1.0
    assert recall_at_k(ranking, ["a", "d"], 3) == 0.5
    assert recall_at_k(ranking, ["a", "d"], 10) == 1.0


def test_recall_with_empty_ranking_is_zero():
    assert recall_at_k([], ["a"], 5) == 0.0


@pytest.mark.parametrize(
    ("ranking", "relevant", "expected"),
    [
        (["a", "b", "c"], ["a"], 1.0),
        (["a", "b", "c"], ["c"], 1 / 3),
        (["a"], ["z"], 0.0),
    ],
)
def test_reciprocal_rank_uses_first_relevant(ranking, relevant, expected):
    assert reciprocal_rank(ranking, relevant) == pytest.approx(expected)


def test_reciprocal_rank_with_two_relevant_takes_the_earliest():
    assert reciprocal_rank(["x", "b", "a"], ["a", "b"]) == 0.5


@pytest.mark.parametrize("function", [recall_at_k, reciprocal_rank])
def test_metrics_reject_queries_without_relevant_passages(function):
    args = (["a"], []) + ((1,) if function is recall_at_k else ())
    with pytest.raises(ValueError, match="undefined"):
        function(*args)


def test_metrics_reject_duplicate_ids_in_a_ranking():
    with pytest.raises(ValueError, match="duplicate"):
        recall_at_k(["a", "a"], ["a"], 1)
    with pytest.raises(ValueError, match="duplicate"):
        reciprocal_rank(["a", "b", "a"], ["b"])


@pytest.mark.parametrize("k", [0, -1])
def test_recall_rejects_non_positive_k(k):
    with pytest.raises(ValueError, match="k must"):
        recall_at_k(["a"], ["a"], k)


def _outcomes():
    return [
        QueryOutcome("q01", "keyword", ("a",), ("a", "b")),
        QueryOutcome("q02", "keyword", ("c",), ("b", "c")),
        QueryOutcome("q03", "paraphrase", ("d",), ()),
        QueryOutcome("q04", "no_answer", (), ()),
        QueryOutcome("q05", "no_answer", (), ("a",)),
    ]


def test_summarise_hand_calculated_values():
    report = summarise(_outcomes(), [1, 2])
    overall = report["overall"]
    assert overall == {
        "queries": 5,
        "answerable": 3,
        "no_answer": 2,
        "recall@1": 0.3333,
        "recall@2": 0.6667,
        "mrr": 0.5,
        "answerable_empty_rate": 0.3333,
        "no_answer_accuracy": 0.5,
    }
    assert report["by_kind"]["keyword"]["mrr"] == 0.75
    assert report["by_kind"]["no_answer"]["recall@1"] is None
    assert report["by_kind"]["no_answer"]["no_answer_accuracy"] == 0.5


def test_first_relevant_rank():
    assert _outcomes()[1].first_relevant_rank == 2
    assert _outcomes()[2].first_relevant_rank is None


@pytest.mark.parametrize(
    ("outcomes", "ks", "message"),
    [
        ([], [1], "No outcomes"),
        ([QueryOutcome("q01", "keyword", ("a",), ())], [], "positive"),
        ([QueryOutcome("q01", "keyword", ("a",), ())], [0], "positive"),
        (
            [
                QueryOutcome("q01", "keyword", ("a",), ()),
                QueryOutcome("q01", "keyword", ("a",), ()),
            ],
            [1],
            "Duplicate",
        ),
    ],
)
def test_summarise_rejects_invalid_input(outcomes, ks, message):
    with pytest.raises(ValueError, match=message):
        summarise(outcomes, ks)
