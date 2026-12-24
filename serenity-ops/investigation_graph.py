"""Optional LangGraph workflow for reviewing one sanitized failure."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from retrieval import retrieve


class Investigation(TypedDict, total=False):
    failure: int
    evidence: dict
    history: dict
    review: str


def build_graph(db_path, explain=None):
    """Build a graph. The optional explainer receives derived evidence only."""
    def read_evidence(state):
        uri = Path(db_path).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            row = db.execute("""SELECT f.id,f.run,f.actual,f.expected,f.category,d.data
                FROM failures f LEFT JOIN diagnostics d ON d.failure=f.id WHERE f.id=?""",
                (state["failure"],)).fetchone()
            if not row:
                raise ValueError("Unknown failure")
            evidence = dict(row)
            evidence["diagnostics"] = json.loads(evidence.pop("data") or "{}")
            history = retrieve(db, state["failure"])
            return {"evidence": evidence, "history": history}

    def draft(state):
        payload = {"evidence": state["evidence"], "history": state["history"]}
        if explain is None:
            return {"review": "Review the evidence and historical matches. No model was configured."}
        return {"review": explain(payload)}

    graph = StateGraph(Investigation)
    graph.add_node("retrieve", read_evidence)
    graph.add_node("draft", draft)
    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "draft")
    graph.add_edge("draft", END)
    return graph.compile()
