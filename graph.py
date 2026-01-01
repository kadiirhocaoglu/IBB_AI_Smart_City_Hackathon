import sqlite3
import json
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.sqlite import SqliteSaver 
from langchain_core.messages import AIMessage, ToolMessage

# nodes.py dosyasından agent_node ve tool_node'u çekiyoruz
from nodes import agent_node, tool_node
from states import AgentState
from dotenv import load_dotenv

load_dotenv()

def should_continue(state: AgentState):
    """
    Agent'ın bir sonraki adımına karar verir ve log basar.
    """
    messages = state["messages"]
    last_message = messages[-1]
    
    # Eğer Agent bir araç çağırmaya karar verdiyse
    if last_message.tool_calls:
        print(f"\n[DEBUG] 🤖 Agent KARARI: Araç Çağırılacak")
        for tool_call in last_message.tool_calls:
            print(f"  ➡️  Araç: {tool_call['name']}")
            print(f"  📦  Argümanlar: {json.dumps(tool_call['args'], ensure_ascii=False)}")
        return "tools"
    
    # Eğer araç çağrısı yoksa bitir
    print(f"\n[DEBUG] 🏁 Agent KARARI: İşlem Bitti. Son Cevap Hazırlanıyor.")
    return END

def debug_tool_node(state):
    """
    ToolNode'u sarmalayarak (wrap) çıktıları konsola basan fonksiyon.
    """
    print("\n[DEBUG] ⚙️  Araçlar Çalıştırılıyor...")
    
    # --- DÜZELTME BURADA ---
    # tool_node bir obje olduğu için direkt tool_node(state) diyemeyiz.
    # .invoke(state) metodunu kullanmalıyız.
    result = tool_node.invoke(state)
    
    # Çıktıları loglayalım
    for message in result.get("messages", []):
        if isinstance(message, ToolMessage):
            # İçerik çok uzunsa kırparak gösterelim
            content_preview = str(message.content)[:200] + "..." if len(str(message.content)) > 200 else str(message.content)
            print(f"  ✅  Araç Çıktısı ({message.name}): {content_preview}")
            if message.status == "error":
                print(f"  ❌  Hata: {message.content}")

    return result

# --- Graph Kurulumu ---
workflow = StateGraph(AgentState)

workflow.add_node("agent", agent_node)
# Orijinal 'tool_node' yerine bizim yazdığımız 'debug_tool_node'u kullanıyoruz
workflow.add_node("tools", debug_tool_node)

workflow.set_entry_point("agent")

workflow.add_conditional_edges(
    "agent", 
    should_continue, 
    {"tools": "tools", END: END}
)

workflow.add_edge("tools", "agent")

# --- Hafıza ve Derleme ---
db_path = "ibb_memory.db"

conn = sqlite3.connect(db_path, check_same_thread=False)
conn.execute("PRAGMA journal_mode=WAL;") 
conn.commit()

memory = SqliteSaver(conn)

app = workflow.compile(checkpointer=memory)