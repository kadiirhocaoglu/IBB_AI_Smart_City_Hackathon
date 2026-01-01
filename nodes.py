from langgraph.prebuilt import ToolNode
from tools import all_tools  
from chains import get_agent_response

def agent_node(state):
    response = get_agent_response(state["messages"])
    return {"messages": [response]}

tool_node = ToolNode(all_tools)