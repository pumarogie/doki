from doki.evals import extraction as evaluation


def test_mock_provider_runs_end_to_end():
    report = evaluation.run(4)
    assert set(report["per_field"]) == set(evaluation.FIELDS)
    assert 0 <= report["accuracy"] <= 1
