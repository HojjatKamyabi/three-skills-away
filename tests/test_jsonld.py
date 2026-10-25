from datetime import date

from conftest import FIXTURES

from jobmarket.jsonld import find_jobposting, jobposting_to_job


def test_finds_jobposting_among_other_json_ld_blocks():
    html = (FIXTURES / "stepstone_jobposting.html").read_text(encoding="utf-8")
    posting = find_jobposting(html)
    assert posting is not None and posting["@type"] == "JobPosting"

    job = jobposting_to_job(posting, source="stepstone", source_id="11713465", url=None)
    assert job.title == "Data Engineer* / Machine Learning Engineer*"
    assert job.company == "inovex GmbH"
    assert job.country == "DE"
    assert job.posted_at == date(2026, 10, 7)
    assert job.description == "Du baust ML-Pipelines mit Python.\n- Spark\n- Kubernetes"


def test_graph_and_missing_cases():
    graph = (
        '<script type="application/ld+json">'
        '{"@graph": [{"@type": "JobPosting", "title": "X"}]}</script>'
    )
    assert find_jobposting(graph) == {"@type": "JobPosting", "title": "X"}
    assert find_jobposting("<html>no data</html>") is None
    assert find_jobposting('<script type="application/ld+json">{broken</script>') is None
