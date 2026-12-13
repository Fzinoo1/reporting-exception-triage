"""Acceptance criteria 23-24: narratives and the LLM guard."""

from types import SimpleNamespace

from exception_triage.narrative import grounding_violations, summarise, template_summary


class FakeClient:
    """Stands in for the Anthropic client. No network."""

    def __init__(self, text, stop_reason="end_turn"):
        self.calls = 0
        block = SimpleNamespace(type="text", text=text)
        response = SimpleNamespace(content=[block], stop_reason=stop_reason)

        def create(**kwargs):
            self.calls += 1
            self.kwargs = kwargs
            return response

        self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))


def _evidence(triaged, status="auto_linked"):
    return next(r.evidence for r in triaged["results"] if r.status == status)


def test_ac23_template_narratives_are_grounded(triaged):
    for r in triaged["results"]:
        assert grounding_violations(r.narrative, r.evidence) == [], r.narrative


def test_template_mentions_issue_and_approval(triaged):
    ev = _evidence(triaged)
    text = template_summary(ev)
    assert ev["issue"]["issue_id"] in text and "Approval status" in text


def test_ac24_guard_rejects_invented_number(triaged):
    ev = _evidence(triaged)
    iid = ev["issue"]["issue_id"]
    client = FakeClient(f"{iid} impacts 987654 transactions.")
    text, info = summarise(ev, use_llm=True, client=client)
    assert client.calls == 1
    assert info["source"] == "template" and "987654" in info["ungrounded"]
    assert text == template_summary(ev)


def test_ac24_guard_rejects_invented_issue_id(triaged):
    ev = _evidence(triaged)
    text, info = summarise(ev, use_llm=True, client=FakeClient("This is really KI-009."))
    assert info["source"] == "template" and "KI-009" in info["ungrounded"]


def test_guard_accepts_grounded_llm_output(triaged):
    ev = _evidence(triaged)
    iid = ev["issue"]["issue_id"]
    n = ev["impact"]["impacted_count"]
    client = FakeClient(
        f"Exception {ev['exception']['exception_id']} belongs to {iid}, "
        f"which impacts {n:,} transactions."
    )
    text, info = summarise(ev, use_llm=True, client=client)
    assert info["source"] == "llm" and iid in text


def test_refusal_falls_back_to_template(triaged):
    ev = _evidence(triaged)
    text, info = summarise(ev, use_llm=True, client=FakeClient("x", stop_reason="refusal"))
    assert info["source"] == "template" and text == template_summary(ev)


def test_no_llm_by_default(triaged):
    ev = _evidence(triaged, "unknown")
    text, info = summarise(ev)
    assert info == {"source": "template"} and "investigation queue" in text
