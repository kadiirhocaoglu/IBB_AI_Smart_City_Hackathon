import uuid
from typing import Optional
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage
from typing import Optional
from scraper import MetroArizaScraper
from fastapi import Query
from pydantic import EmailStr
from graph import app as agent_app    
from sub_agent import metro_app


# Scraper instance (cache ve live veri)
scraper = MetroArizaScraper()

# graph.py dosyasından 'app' nesnesini çağırıyoruz
from graph import app as agent_app 

class EmailRequest(BaseModel):
    to_email: EmailStr
    subject: str
    body: str
    pdf_path: str

# --- Veri Modelleri ---
class ChatRequest(BaseModel):
    message: str
    thread_id: Optional[str] = None 

class ChatResponse(BaseModel):
    response: str
    thread_id: str

class StatusResponse(BaseModel):
    status: str
    detail: str
    isFinished: bool

# --- Uygulama ---
app = FastAPI(
    title="İBB Destek Asistanı API",
    version="1.0"
)


import sys

def translate_state_to_human(messages, thread_id=None, app_instance=None):
    """
    Recursive (iç içe) durum takibi yapan fonksiyon.
    """
    if not messages:
        return "Hazır", "Sistem göreve hazır.", True
    
    last_message = messages[-1]
    
    # 1. Kullanıcıdan Mesaj Geldi
    if isinstance(last_message, HumanMessage):
        return "Analiz Ediliyor", "Talebiniz inceleniyor...", False
    
    # 2. AI Tool Çağırdı
    if isinstance(last_message, AIMessage) and last_message.tool_calls:
        tool_call = last_message.tool_calls[0]
        tool_name = tool_call["name"]
        
        # --- SUB-AGENT TAKİBİ ---
        if tool_name == "consult_metro_specialist": # Ana ajandaki tool ismi
            status_text = "Uzmana Danışılıyor"
            detail_text = "Metro Teknik Uzmanı devreye alındı."
            
            # Eğer thread_id ve sub-agent instance varsa derinlemesine bak
            if thread_id and app_instance:
                # Thread ID formatı: 'session_123_sub' şeklinde olmalı
                sub_thread_id = f"{thread_id}_sub"
                sub_config = {"configurable": {"thread_id": sub_thread_id}}
                
                try:
                    # Alt ajanın son durumunu veritabanından çek
                    sub_state = app_instance.get_state(sub_config)
                    
                    if sub_state and sub_state.values.get("messages"):
                        # RECURSIVE: Kendini tekrar çağır
                        sub_short, sub_detail, sub_finished = translate_state_to_human(
                            sub_state.values["messages"],
                            thread_id=None, # Sonsuz döngü olmasın diye ID göndermiyoruz
                            app_instance=None
                        )
                        
                        # Alt ajan bitmediyse onun detayını göster
                        if not sub_finished:
                            return f"Uzman: {sub_short}", sub_detail, False
                        else:
                            return "Veriler Birleştiriliyor", "Uzman yanıtı ana sisteme aktarılıyor.", False
                            
                except Exception as e:
                    print(f"Sub-Agent DB Hatası: {e}")
            
            return status_text, detail_text, False

        # --- ALT AJANIN KENDİ ARAÇLARI (Recursive çağrıda buraya düşer) ---
        if tool_name == "list_metro_apis": return "API Keşfi", "Metro servisleri taranıyor...", False
        if tool_name == "search_api_docs": return "Doküman Okuma", "Servis parametreleri inceleniyor...", False
        if tool_name == "call_metro_api": return "Metro Bağlantısı", "Canlı veriler çekiliyor...", False
        if tool_name == "get_arizalar": return "Arıza Kontrolü", "Hat/İstasyon durumları sorgulanıyor...", False
        if tool_name == "get_ozet": return "Özet Çıkarılıyor", "Genel durum raporu hazırlanıyor...", False
        
        # --- ANA AJANIN DİĞER ARAÇLARI ---
        return "İşlem Yapılıyor", f"{tool_name} aracı çalışıyor...", False

    # 3. Tool Sonucu Geldi
    if isinstance(last_message, ToolMessage):
        if last_message.name == "consult_metro_specialist":
            return "Yanıt İşleniyor", "Uzman verileri birleştiriliyor...", False
        return "Veri Analizi", "Gelen sonuçlar değerlendiriliyor...", False

    # 4. Yanıt Hazır
    if isinstance(last_message, AIMessage):
        return "Tamamlandı", "Cevap hazır.", True

    return "Bekleniyor", "İşlem sürüyor.", False

# DİKKAT: 'async' YOK. Bu sayede bloklanma önlenir.
@app.post("/chat", response_model=ChatResponse)
def chat_endpoint(request: ChatRequest):
    try:
        # Frontend ID göndermezse yeni oluştur
        thread_id = request.thread_id if request.thread_id else str(uuid.uuid4())
        
        config = {"configurable": {"thread_id": thread_id}}
        inputs = {"messages": [HumanMessage(content=request.message)]}
        
        # Agent'ı çalıştır (Bloklayıcı işlem thread havuzunda çalışır)
        result = agent_app.invoke(inputs, config=config)
        
        last_message = result["messages"][-1]
        
        return ChatResponse(
            response=last_message.content,
            thread_id=thread_id
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"İşlem hatası: {str(e)}")

# DİKKAT: 'async' YOK.
@app.get("/status/{thread_id}", response_model=StatusResponse)
def get_status(thread_id: str):
    try:
        config = {"configurable": {"thread_id": thread_id}}
        
        # Veritabanından o anki durumu çek
        current_state = agent_app.get_state(config)
        
        # Eğer oturum yoksa veya mesaj yoksa
        if not current_state or not current_state.values:
            return StatusResponse(status="Bekleniyor", detail="Oturum başlatılmadı.", isFinished=True)
            
        messages = current_state.values.get("messages", [])
        
        # Durumu insan diline çevir
        short_status, detailed_status, is_finished = translate_state_to_human(
        messages, 
        thread_id=thread_id, 
        app_instance=metro_app 
    )
        
        return StatusResponse(
            status=short_status,
            detail=detailed_status,
            isFinished=is_finished
        )
        
    except Exception as e:
        # DB kilitliyse veya başka hata varsa
        return StatusResponse(status="Hata", detail=str(e), isFinished=True)
    

# ----------------------------
# TOOL ENDPOINTLER
# ----------------------------

@app.get("/api/arizalar")
def tools_get_arizalar(
    hat: Optional[str] = Query(None),
    istasyon: Optional[str] = Query(None),
    ekipman: Optional[str] = Query(None),
    durum: Optional[str] = Query(None)
):
    """
    Tool için: Arızaları getirir. Opsiyonel filtreler desteklenir.
    """
    try:
        result = scraper.get_arizalar()
        if not result['success']:
            return {"success": False, "error": result['error']}
        
        arizalar = result['data']['arizalar']
        
        # Filtreleme
        if hat:
            arizalar = [a for a in arizalar if a['hat_kodu'].upper() == hat.upper()]
        if istasyon:
            arizalar = [a for a in arizalar if istasyon.lower() in a['istasyon_adi'].lower()]
        if ekipman:
            arizalar = [a for a in arizalar if ekipman.lower() in a['ekipman_turu_aciklama'].lower()]
        if durum:
            arizalar = [a for a in arizalar if durum.lower() in a['durum'].lower()]
        
        ozet = scraper._create_summary(arizalar)
        
        return {"success": True, "data": {"arizalar": arizalar, "ozet": ozet}}
    
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/ozet")
def tools_get_ozet():
    """Tool için: sadece özet bilgilerini döner."""
    try:
        result = scraper.get_arizalar()
        if not result['success']:
            return {"success": False, "error": result['error']}
        return {"success": True, "data": result['data']['ozet']}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/hat/{hat_kodu}")
def tools_get_hat_arizalari(hat_kodu: str):
    """Tool için: Belirli bir hattın arızalarını getirir."""
    try:
        result = scraper.get_arizalar()
        if not result['success']:
            return {"success": False, "error": result['error']}
        
        arizalar = [a for a in result['data']['arizalar'] if a['hat_kodu'].upper() == hat_kodu.upper()]
        return {"success": True, "data": {"hat_kodu": hat_kodu, "arizalar": arizalar, "ariza_sayisi": len(arizalar)}}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/istasyon/{istasyon_adi}")
def tools_get_istasyon_arizalari(istasyon_adi: str):
    """Tool için: Belirli bir istasyonun arızalarını getirir."""
    try:
        result = scraper.get_arizalar()
        if not result['success']:
            return {"success": False, "error": result['error']}
        
        arizalar = [a for a in result['data']['arizalar'] if istasyon_adi.lower() in a['istasyon_adi'].lower()]
        return {"success": True, "data": {"istasyon_adi": istasyon_adi, "arizalar": arizalar, "ariza_sayisi": len(arizalar)}}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/hatlar")
def tools_get_hatlar():
    """Tool için: Sistemdeki tüm hatları listeler."""
    try:
        result = scraper.get_arizalar()
        if not result['success']:
            return {"success": False, "error": result['error']}
        
        hatlar = list(result['data']['ozet']['hat_bazinda_dagilim'].keys())
        return {"success": True, "data": {"hatlar": sorted(hatlar), "toplam_hat_sayisi": len(hatlar)}}
    except Exception as e:
        return {"success": False, "error": str(e)}    
    
