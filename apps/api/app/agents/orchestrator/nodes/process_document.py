from ....agents.state import SingleDocState
from ....agents.document_agent.graph import document_agent


async def process_document_node(state: SingleDocState) -> dict:
    """
    Wrapper around the document agent sub-graph.
    Called N times in parallel by LangGraph via the Send API from fanout.

    Returns result wrapped in parallel_results so LangGraph's Annotated[list, add]
    accumulator in HRAuditState collects all branch results before join runs.
    """
    result = await document_agent.ainvoke(state)
    return {"parallel_results": [dict(result)]}
