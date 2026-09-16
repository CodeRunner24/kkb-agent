"""Catching the "half-reloaded app" state, where Streamlit has new page code but old engine code.

Streamlit re-imports the modules it watches when their files change, but the reload is best-effort:
after an edit the running server can hold a new app/views/*.py together with an old kkb_agent module.
The call then fails deep inside with something like

    TypeError: run() got an unexpected keyword argument 'vision'

which looks like a bug in the engine. It is not: the process needs restarting. These helpers spot the
mismatch before the call (`missing_arguments`) and translate the error after it (`stale_reload_error`).
"""
import inspect

RESTART = ("Uygulama yarı yenilenmiş durumda: sayfa kodu yeni, motor kodu eski. "
           "Sunucuyu yeniden başlatın (terminalde Ctrl+C, sonra `streamlit run app/streamlit_app.py`).")


def missing_arguments(function, *names: str) -> list[str]:
    """Which of these keyword arguments the loaded function does not accept (empty when all are fine)."""
    try:
        parameters = inspect.signature(function).parameters
    except (TypeError, ValueError):   # builtins and C functions have no signature
        return []
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return []
    return [name for name in names if name not in parameters]


def stale_reload_error(error: BaseException) -> bool:
    """True when the failure is the reload mismatch rather than a real bug."""
    return isinstance(error, TypeError) and "unexpected keyword argument" in str(error)
