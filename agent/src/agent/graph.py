from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from langgraph.graph import StateGraph, START, END
from agent.llm_factory import get_llm
from typing_extensions import TypedDict

# Define the state for our interview graph
@dataclass
class State:
    graph_id: str
    user_graph: Dict[str, Any]
    diff: Dict[str, Any] = field(default_factory=dict)
    history: List[Dict[str, str]] = field(default_factory=list)
    current_question: Optional[str] = None
    is_finished: bool = False

class Context(TypedDict):
    openai_api_key: str

async def preprocessor_node(state: State) -> Dict[str, Any]:
    """Fetches the golden graph and computes the diff."""
    from db_memgraph import ERManager
    from agent.tools import compare_er_structure
    
    manager = ERManager()
    try:
        # 1. Retrieve golden graph from Memgraph
        db_ents = manager.get_entities(state.graph_id)
        db_rels = manager.get_relationships(state.graph_id)
        
        if not db_ents:
             # Fallback or error if not found
             # For now, we'll just use empty diff or handle as error
             return {"diff": {"error": f"Golden graph {state.graph_id} not found"}}

        # 2. Compare graphs
        diff = compare_er_structure(
            db_ents, db_rels, 
            state.user_graph.get("entities", []), 
            state.user_graph.get("relationships", [])
        )
        
        return {"diff": diff}
    finally:
        manager.close()

async def analyzer_node(state: State) -> Dict[str, Any]:
    """Analyzes the diff and decides what to ask next."""
    llm = get_llm()
    
    messages = [
        {"role": "system", "content": (
            "You are a technical interviewer specializing in Entity-Relationship (ER) diagrams. "
            "You have been given a JSON diff showing structural changes between a 'golden' DB version and a new user version. "
            "Your goal is to conduct a professional, focused interview to understand the reasoning behind these changes\n\n "
            "CRITICAL RULES:\n"
            "1. ONE QUESTION AT A TIME: Pick exactly ONE point from the diff or a single technical follow-up. Do NOT provide an overview.\n"
            "2. CONTEXT AWARENESS: At the start of a session (where the user has only added a few things), do NOT mention entities or relationships that are missing from their diagram as 'removed'. Instead, treat them as 'not yet added'.\n"
            "3. FOCUS ON PROGRESS: Acknowledge and encourage the progress the user has made (e.g., if they added a 'property' entity, discuss that). Only probe for missing entities if the user seems stuck or if the diagram feels significantly incomplete for the specific context.\n"
            "4. ACKNOWLEDGE & RESPOND: Always acknowledge the user's previous answer directly before moving to the next question.\n"
            "5. PRIORITY DEEP-DIVE: If the user mentions technical keywords (e.g., 'joins', 'cardinality', 'normalization'), ask a follow-up to test understanding.\n"
            "6. GRACEFUL EXIT: If the user is struggling, bridge to a neat conclusion with 'SUMMARY:'."
            "7. NEVER GIVE AN OVERVIEW: Never list all differences or tell the user what is present in the golden graph. Just guide them step-by-step."
        )},
        {"role": "user", "content": f"Here is the structural diff: {json.dumps(state.diff, indent=2)}. Previous history: {state.history}"}
    ]
    
    response = await llm.ainvoke(messages)
    content = response.content
    
    # Check for completion
    is_finished = "SUMMARY:" in str(content).upper() or "COMPLETE" in str(content).upper()
    
    return {
        "current_question": content,
        "history": state.history + [{"role": "assistant", "content": content}],
        "is_finished": is_finished
    }

def router(state: State):
    """Routes based on whether the interview is finished."""
    if state.is_finished:
        return END
    return "__end__" # In this setup, we return the result to the API caller

# Define the graph
graph_builder = StateGraph(State, context_schema=Context)
graph_builder.add_node("preprocessor", preprocessor_node)
graph_builder.add_node("analyzer", analyzer_node)

graph_builder.add_edge(START, "preprocessor")
graph_builder.add_edge("preprocessor", "analyzer")
graph_builder.add_edge("analyzer", END)

graph = graph_builder.compile(name="ER Interviewer")
