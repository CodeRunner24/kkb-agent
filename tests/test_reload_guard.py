"""A half-reloaded Streamlit app must say so, instead of failing with a TypeError deep inside."""
from app import reload_guard
from app.engine_diagram import pipeline_nodes
from kkb_agent.agents.engine import run


def old_run(question, iteration=1, thinking=False, on_event=None, session=None):
    """The engine as it looked before visual reading was added."""


def test_the_pages_and_the_engine_agree_on_the_arguments_they_pass():
    assert reload_guard.missing_arguments(run, "vision", "thinking", "session", "on_event") == []
    assert reload_guard.missing_arguments(pipeline_nodes, "vision", "thinking", "result", "events", "running") == []


def test_an_old_module_is_reported_by_name():
    assert reload_guard.missing_arguments(old_run, "vision") == ["vision"]
    assert reload_guard.missing_arguments(old_run, "thinking") == []


def test_anything_taking_kwargs_is_accepted():
    assert reload_guard.missing_arguments(lambda **kwargs: None, "vision") == []


def test_the_reload_mismatch_is_told_apart_from_a_real_bug():
    try:
        old_run("soru", vision=True)
    except TypeError as error:
        assert reload_guard.stale_reload_error(error)
    assert not reload_guard.stale_reload_error(TypeError("unsupported operand type(s)"))
    assert not reload_guard.stale_reload_error(ValueError("unexpected keyword argument"))
