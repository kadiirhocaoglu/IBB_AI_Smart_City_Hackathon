from typing import TypedDict, Annotated, List
import operator
from langchain_core.messages import BaseMessage


class AgentState(TypedDict):
    # Mesajlar listesi. 'operator.add' sayesinde yeni mesajlar eskisinin üzerine yazılmaz, listeye eklenir.
    messages: Annotated[List[BaseMessage], operator.add]