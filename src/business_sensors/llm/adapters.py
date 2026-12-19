"""Synchronous structured-output bridges. Framework objects belong to the host."""
import json

from ..core import Unavailable, encode


def adapter(invoke):
    """Adapt a function receiving {question, evidence} to the Runtime model contract."""
    def judge(question, evidence):
        try:
            result = invoke({"question": question, "evidence": evidence})
            if isinstance(result, str):
                result = json.loads(result)
            if not isinstance(result, dict):
                raise ValueError("Expected object")
            encode(result)
            return result
        except Exception as exc:
            raise Unavailable("Framework request failed or returned invalid JSON") from exc
    return judge


def langchain(runnable):
    """A LangChain runnable or LangGraph graph returning a mapping or JSON text."""
    return adapter(runnable.invoke)


def haystack(pipeline, *, component, output, socket="result"):
    """Send inputs to one component and select a terminal output socket."""
    return adapter(lambda payload: pipeline.run({component: payload})[output][socket])
