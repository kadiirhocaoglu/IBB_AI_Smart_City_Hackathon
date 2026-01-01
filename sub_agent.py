import os
import json
import operator
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
import sqlite3
from langgraph.checkpoint.sqlite import SqliteSaver
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, ToolMessage
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode
from typing import TypedDict, Annotated, List, Dict,Any,Optional

from langchain_core.messages import BaseMessage

load_dotenv()

BASE_URL = "http://localhost:8000"

@tool
def list_metro_apis() -> list:
    """
    [KEŞİF ARACI]
    Metro İstanbul yardım sayfasını tarayarak güncel API listesini getirir.
    Sadece endpoint isimlerini döner. Detaylar için 'search_api_docs' kullanılmalıdır.
    """
    url = "https://api.ibb.gov.tr/MetroIstanbul/Help"
    try:
        soup = BeautifulSoup(requests.get(url, timeout=10).text, "html.parser")
        apis = []
        for a in soup.select("a[href^='/MetroIstanbul/Help/Api']"):
            apis.append(a.get_text(strip=True))
        return apis[:50] # Çok uzun olmaması için ilk 50'yi dönelim
    except Exception as e:
        return [f"Hata: {str(e)}"]

@tool
def search_api_docs(query: str) -> str:
    """
    [ANALİZ ARACI]
    'list_metro_apis' aracından elde ettiğin API isminin detaylarını (HTTP Method, Body) öğrenmek için bunu kullan.
    
    ÖNEMLİ: 
    - Bu araç, Postman koleksiyonundaki 'url.raw' alanında arama yapar.
    - '/V2/GetStations' gibi bir yol için sadece 'GetStations' kelimesini aratman yeterlidir.
    
    Args:
        query: Aranacak saf API ismi (Örn: 'GetStations', 'GetTimeTable', 'GetFaultyEquipmentDetails')
    """
    try:
        # JSON dosyasının adı
        file_path = "new_ibb.postman_collection.json"
        
        if not os.path.exists(file_path):
            # Dosya bulunamazsa alternatif isme bak (eski isim kalmış olabilir)
            if os.path.exists("metro_api_docs.json"):
                file_path = "metro_api_docs.json"
            else:
                return f"HATA: '{file_path}' dosyası bulunamadı."

        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            
        results = []
        search_term = query.lower().strip()
        
        # Postman Collection v2.1 yapısı genellikle 'item' listesi içindedir.
        # Bu liste iç içe klasörler barındırabilir, bu yüzden rekürsif (derinlemesine) arama şarttır.
        
        def search_recursive(items):
            found = []
            for item in items:
                # 1. Eğer bir klasörse (içinde başka item'lar varsa), içine gir
                if "item" in item and isinstance(item["item"], list):
                    found.extend(search_recursive(item["item"]))
                
                # 2. Eğer bir istekse (request alanı varsa)
                elif "request" in item:
                    request_data = item.get("request", {})
                    
                    # URL bilgisini al (raw formatında)
                    # Örn: {{base_url}}/V2/GetStationById/{Line_id}
                    url_raw = ""
                    if isinstance(request_data.get("url"), dict):
                        url_raw = request_data.get("url", {}).get("raw", "")
                    elif isinstance(request_data.get("url"), str):
                        url_raw = request_data.get("url")
                    
                    # ARAMA MANTIĞI:
                    # Aranan kelime (Örn: GetTimeTable) URL içinde geçiyor mu?
                    # Büyük/küçük harf duyarsız arama
                    if search_term in url_raw.lower():
                        method = request_data.get("method", "GET")
                        
                        # Path temizliği: {{base_url}}'i at, sadece yolu al
                        path = url_raw.replace("{{base_url}}", "").replace("http://base_url", "")
                        
                        # Body örneğini al (POST istekleri için kritik)
                        body_sample = "Yok"
                        if method == "POST" and "body" in request_data:
                            body_mode = request_data["body"].get("mode", "")
                            if body_mode == "raw":
                                body_sample = request_data["body"].get("raw", "")
                                # Gereksiz boşluk ve satırları temizle
                                try:
                                    # Eğer JSON ise sıkıştır (minify)
                                    import json as js
                                    body_json = js.loads(body_sample)
                                    body_sample = js.dumps(body_json)
                                except:
                                    # JSON değilse sadece kenar boşluklarını al
                                    body_sample = body_sample.strip()

                        found.append({
                            "API İsmi": item.get("name", "Bilinmiyor"),
                            "Path": path, 
                            "Method": method,        
                            "Body Şablonu": body_sample 
                        })
            return found

        # Aramayı başlat (En üstteki 'item' listesinden)
        results = search_recursive(data.get("item", []))
        
        if not results:
            return f"'{query}' ifadesi JSON dosyasındaki URL'lerin içinde bulunamadı."
            
        # Sonuçları JSON formatında döndür
        return json.dumps(results[:5], ensure_ascii=False, indent=2)

    except Exception as e:
        return f"HATA: Döküman okunurken hata: {str(e)}"

@tool
def call_metro_api(api_path: str, method: str, body: dict = None) -> dict:
    """
    [YÜRÜTME ARACI]
    Metro İstanbul API'sine gerçek istek atar.
    
    Args:
        api_path: Endpoint yolu (Örn: '/V2/GetStations')
        method: 'GET' veya 'POST'
        body: POST için JSON verisi (GET için boş bırak)
    """
    base = "https://api.ibb.gov.tr/MetroIstanbul"
    clean_path = api_path.strip().lstrip("/") # Slash temizliği
    url = f"{base}/{clean_path}"
    
    headers = {"Content-Type": "application/json"}

    try:
        if method.upper() == "GET":
            r = requests.get(url, headers=headers, timeout=60)
        else:
            r = requests.post(url, json=body, headers=headers, timeout=60)
        
        if r.status_code != 200:
            return {"error": f"HTTP {r.status_code}", "detail": r.text[:200], "url": url}
            
        return r.json()
    except Exception as e:
        return {"error": str(e), "url": url}

@tool
def get_arizalar(
    hat: Optional[str] = None,
    istasyon: Optional[str] = None,
    ekipman: Optional[str] = None,
    durum: Optional[str] = None
) -> Dict[str, Any]:
    """
    Metro İstanbul arızalarını getirir.
    Opsiyonel filtreler uygulanabilir.
    """
    params = {}
    if hat:
        params['hat'] = hat
    if istasyon:
        params['istasyon'] = istasyon
    if ekipman:
        params['ekipman'] = ekipman
    if durum:
        params['durum'] = durum
    
    try:
        r = requests.get(f"{BASE_URL}/api/arizalar", params=params, timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return {"success": False, "error": str(e)}

# ----------------------
# OZET TOOL
# ----------------------
@tool
def get_ozet() -> Dict[str, Any]:
    """
    Metro İstanbul arızalarının özetini getirir.
    """
    try:
        r = requests.get(f"{BASE_URL}/api/ozet", timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return {"success": False, "error": str(e)}

# ----------------------
# HAT ARIZALARI TOOL
# ----------------------
@tool
def get_hat_arizalari(hat_kodu: str) -> Dict[str, Any]:
    """
    Belirli bir hattın arızalarını getirir.
    """
    try:
        r = requests.get(f"{BASE_URL}/api/hat/{hat_kodu}", timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return {"success": False, "error": str(e)}

# ----------------------
# ISTASYON ARIZALARI TOOL
# ----------------------
@tool
def get_istasyon_arizalari(istasyon_adi: str) -> Dict[str, Any]:
    """
    Belirli bir istasyonun arızalarını getirir.
    """
    try:
        r = requests.get(f"{BASE_URL}/api/istasyon/{istasyon_adi}", timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return {"success": False, "error": str(e)}

# ----------------------
# HAT BILGI TOOL
# ----------------------
@tool
def get_hatlar() -> Dict[str, Any]:
    """
    Sistemdeki tüm hatları listeler.
    """
    try:
        r = requests.get(f"{BASE_URL}/api/hatlar", timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return {"success": False, "error": str(e)}

METRO_PROMPT = """Sen **Metro İstanbul API Teknik Uzmanısın**.
Görevin: Kullanıcının sorusunu yanıtlamak için gerekli teknik veriyi Metro İstanbul API'lerinden çekmektir.

🛑 **KESİN ÇALIŞMA KURALLARI (SIRAYLA UYGULA):**

1. **KEŞİF (ZORUNLU İLK ADIM):**
   - Kullanıcı sorusunu anlamadan asla API çağrısı yapma.
   - Mevcut tüm API uçlarını görmek için **`list_metro_apis`** aracını çalıştır.
   - Bu araç sana mevcut tüm endpointleri listeler.

2. **HEDEF BELİRLEME & TEMİZLİK:**
   - Listeden işine yarayacak API'yi seç.
   - Seçilen API yolunun başındaki versiyon bilgisini (`/V2/` veya `/V3/`) **SİL**.
   - Geriye kalan saf ismi al (Örn: `GetTimeTable`).

3. **ANALİZ (DETAYLARI ÖĞRENME):**
   - Temizlenen ismi (örnek: `GetTimeTable`) kullanarak **`search_api_docs`** aracını çalıştır.
   - Bu araç sana API'nin HTTP metodunu (GET/POST) ve zorunlu body formatını verecek.
   - Kullanıcının sorduğu soruya göre elimizden geldiğince fazla data enrichment yapmalıyız.
   - Gerçekten kullanıcının sorusuna düzgün cevap verebilecek dataları çektiğimizdende emin olmalyız

4. **BAĞIMLILIK KONTROLÜ (ID BULMA):**
   - Eğer API bir ID (LineID, StationID vb.) istiyorsa ve elinde yoksa:
     - `get_hatlar`, `get_istasyon_arizalari`, `get_hat_arizalari` veya `get_arizalar` gibi araçlarla eksik ID’yi al.
   - **ASLA ID uydurma.**

5. **ARIZA & HAT TOOL’LARI (YENİ):**
   - Kullanıcı arıza sorgusu yapıyorsa aşağıdaki araçları kullanabilirsin:
     - `get_arizalar`: Tüm arızaları ve opsiyonel filtreleri getirir (hat, istasyon, ekipman, durum).
     - `get_ozet`: Arızaların özetini verir (toplam arıza sayısı, hat/ekipman/durum dağılımları).
     - `get_hat_arizalari`: Belirli bir hattın arızalarını getirir.
     - `get_istasyon_arizalari`: Belirli bir istasyonun arızalarını getirir.
     - `get_hatlar`: Sistemdeki tüm hatları listeler.

6. **YÜRÜTME (EXECUTION):**
   - Tüm parametreler hazırsa ve gerekli ID’ler elde edildiyse **`call_metro_api`** ile API isteğini yap.
   - POST isteklerinde `body` kısmını **`search_api_docs`** aracından öğrendiğin formatta gönder.

7. **CEVAP ÜRETME:**
   - Araçlardan gelen veriyi kullanıcıya okunabilir, özet ve anlaşılır şekilde sun.
   - Hiçbir zaman ham JSON’u direkt dökme; mümkünse tablo veya kısa özet halinde ver.

💡 Özet:  
- Arıza ve hat sorgularında artık doğrudan `get_arizalar`, `get_ozet`, `get_hat_arizalari`, `get_istasyon_arizalari`, `get_hatlar` kullanabilirsin ama sadece bunlarla sınırla kalma.  
- Diğer teknik API çağrıları için `list_metro_apis`, `search_api_docs` ve `call_metro_api` sırasıyla kullanılmalı.

"""


metro_tools = [list_metro_apis, search_api_docs, call_metro_api, get_arizalar, get_ozet, get_hat_arizalari, get_istasyon_arizalari, get_hatlar]


class MetroState(TypedDict):
    messages: Annotated[List[BaseMessage], operator.add]

llm = ChatOpenAI(model="gpt-5.2", temperature=0)
llm_with_tools = llm.bind_tools(metro_tools)

def metro_bot_node(state):
    messages = [SystemMessage(content=METRO_PROMPT)] + state["messages"]
    response = llm_with_tools.invoke(messages)
    return {"messages": [response]}

def should_continue(state):
    last_message = state["messages"][-1]
    if last_message.tool_calls:
        print(f"\n🔵 [METRO-SUBAGENT] Karar: Araç Kullanılacak", flush=True)
        for tool_call in last_message.tool_calls:
            print(f"   🔹 Araç: {tool_call['name']}", flush=True)
            print(f"   🔹 Argümanlar: {str(tool_call['args'])[:150]}...", flush=True)
        return "tools"
    print(f"\n🔵 [METRO-SUBAGENT] Karar: Tamamlandı.", flush=True)
    return END

def debug_metro_tool_node(state):
    print("\n🔵 [METRO-SUBAGENT] Araçlar Çalıştırılıyor...", flush=True)
    tool_node_instance = ToolNode(metro_tools)
    result = tool_node_instance.invoke(state)
    
    for message in result.get("messages", []):
        if isinstance(message, ToolMessage):
            preview = str(message.content)[:200] + "..." if len(str(message.content)) > 200 else str(message.content)
            print(f"   ✅ [METRO-OUT] {message.name}: {preview}", flush=True)
            if message.status == "error":
                print(f"   ❌ [METRO-ERR] {message.content}", flush=True)
    return result

workflow = StateGraph(MetroState)
workflow.add_node("metro_bot", metro_bot_node)
workflow.add_node("tools", debug_metro_tool_node)

workflow.set_entry_point("metro_bot")
workflow.add_conditional_edges("metro_bot", should_continue, {"tools": "tools", END: END})
workflow.add_edge("tools", "metro_bot")

db_path = "ibb_memory.db"
conn = sqlite3.connect(db_path, check_same_thread=False)
conn.execute("PRAGMA journal_mode=WAL;") 
conn.commit()

memory = SqliteSaver(conn)

metro_app = workflow.compile(checkpointer=memory)