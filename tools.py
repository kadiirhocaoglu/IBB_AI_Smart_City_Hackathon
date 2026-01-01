from random import random
from langchain_core.tools import tool
from tavily import TavilyClient
import requests
from typing import Optional, Union
from bs4 import BeautifulSoup
import os
from dotenv import load_dotenv
from typing import Dict  
from langchain_core.messages import HumanMessage
from sub_agent import metro_app
from datetime import datetime
import random
import markdown
import re 
from weasyprint import HTML, CSS
from weasyprint.text.fonts import FontConfiguration
import datetime
from email_service import EmailService 
from langchain_core.runnables import RunnableConfig
from health_tools import check_ibb_appointments
REPORTS_DIR = "fault_reports"
os.makedirs(REPORTS_DIR, exist_ok=True)



load_dotenv()

tavily_client = TavilyClient(
    api_key=os.getenv("TAVILY_API_KEY")
)

@tool
def tavily_search(query: str, country: str = "turkey") -> Union[dict, str]:
    """
    Tavily search tool.
    Args:
        query: Search query text
        country: Country code (default: turkey)
    Returns:
        Tavily search response
    """
    try:
        response = tavily_client.search(
            query=query,
            country=country
        )
        return response
    except Exception as e:
        return f"HATA: Arama sırasında beklenmedik bir hata oluştu: {str(e)}"

@tool
def scrape_webpage(url: str, max_chars: int = 4000) -> str:
    """
    Scrapes visible text content from a web page.

    Args:
        url: Full webpage URL
        max_chars: Maximum number of characters to return

    Returns:
        Cleaned visible text from the page
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; LangGraphBot/1.0)"
    }

    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
            tag.decompose()

        text = soup.get_text(separator=" ", strip=True)

        return text[:max_chars]

    except requests.exceptions.RequestException as e:
        return f"HATA: '{url}' adresine ulaşılamadı. Bağlantı hatası: {str(e)}"
    except Exception as e:
        return f"HATA: Sayfa içeriği okunamadı. Genel hata: {str(e)}"

@tool
def get_istanbul_weather_forecast(date: Optional[str] = None) -> Union[dict, str]:
    """
    Returns Istanbul-wide weather forecast ONLY.
    
    - Data is city-level (Istanbul overall).
    - District / neighborhood based weather is NOT supported.
    - Optional date can be provided in YYYY-MM-DD format
      (must be within next 7 days).
    
    Do NOT ask user for district information.
    """
    try:
        url = "https://api.open-meteo.com/v1/forecast"

        params = {
            "latitude": 41.0082,
            "longitude": 28.9784,
            "current_weather": True,
            "daily": "temperature_2m_max,temperature_2m_min,weathercode",
            "timezone": "Europe/Istanbul"
        }

        if date:
            params["start_date"] = date
            params["end_date"] = date

        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        daily = data["daily"]

        def day(idx: int):
            return {
                "date": daily["time"][idx],
                "temp_max_c": daily["temperature_2m_max"][idx],
                "temp_min_c": daily["temperature_2m_min"][idx],
                "weather_code": daily["weathercode"][idx],
            }

        result = {
            "city": "Istanbul",
            "current": data.get("current_weather"),
        }

        if date:
            result["requested_date"] = day(0)
        else:
            result.update({
                "today": day(0),
                "tomorrow": day(1),
                "next_7_days": [day(i) for i in range(len(daily["time"]))]
            })

        return result

    except requests.exceptions.RequestException as e:
        return f"HATA: Hava durumu servisine ulaşılamadı. Bağlantı hatası: {str(e)}"
    except Exception as e:
        return f"HATA: Hava durumu bilgisi alınırken beklenmedik hata oluştu: {str(e)}"


@tool
def check_iski_outage(ilce: str, mahalle: str) -> Union[dict, str]:
    """
    İstanbul'daki İSKİ abonelerine ait arıza ve su kesintisi bilgisini kontrol eder.
    
    Args:
        ilce: İlçe adı (string)
        mahalle: Mahalle adı (string)
        
    Returns:
        Eğer arıza/kesinti varsa detayları döner, yoksa bilgi verir.
    """
    try:
        url = "https://iski.istanbul/abone-hizmetleri/ariza-kesinti"
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; LangGraphBot/1.0)"
        }

        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        arizalar = []
        for row in soup.select(".ariza-listesi tr"):
            cols = row.find_all("td")
            if len(cols) >= 3:
                row_ilce = cols[0].get_text(strip=True)
                row_mahalle = cols[1].get_text(strip=True)
                durum = cols[2].get_text(strip=True)
                
                if row_ilce.lower() == ilce.lower() and row_mahalle.lower() == mahalle.lower():
                    arizalar.append({
                        "ilce": row_ilce,
                        "mahalle": row_mahalle,
                        "durum": durum
                    })

        if not arizalar:
            return {
                "message": f"{ilce} / {mahalle} için şu anda kayıtlı arıza veya kesinti yok."
            }

        return {
            "message": f"{ilce} / {mahalle} için arıza/kesinti bilgisi bulundu.",
            "detay": arizalar
        }

    except requests.exceptions.RequestException as e:
        return f"HATA: İSKİ web sitesine ulaşılamadı: {str(e)}"
    except Exception as e:
        return f"HATA: Arıza bilgisi alınırken beklenmedik hata oluştu: {str(e)}"

@tool
def check_bedas_outages(ilce: str) -> Union[dict, str]:
    """
    BEDAŞ planlı elektrik kesintilerini kontrol eder.
    
    Args:
        ilce: İstanbul ilçesi (string)
        
    Returns:
        İlçedeki planlı kesintilerin listesi veya yoksa bilgi mesajı
    """
    try:
        url = "https://www.bedas.com.tr/elektrik-kesintisi-sorgulama"
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; LangGraphBot/1.0)"
        }

        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        # Örnek: planlı kesintiler tablosu
        kesintiler = []
        for row in soup.select(".kesinti-listesi tr"):
            cols = row.find_all("td")
            if len(cols) >= 3:
                row_ilce = cols[0].get_text(strip=True)
                tarih = cols[1].get_text(strip=True)
                detay = cols[2].get_text(strip=True)

                if row_ilce.lower() == ilce.lower():
                    kesintiler.append({
                        "ilce": row_ilce,
                        "tarih": tarih,
                        "detay": detay
                    })

        if not kesintiler:
            return {"message": f"{ilce} ilçesi için planlı elektrik kesintisi bulunmamaktadır."}

        return {
            "message": f"{ilce} ilçesi için planlı elektrik kesintileri bulundu.",
            "detay": kesintiler
        }

    except requests.exceptions.RequestException as e:
        return f"HATA: BEDAŞ web sitesine ulaşılamadı: {str(e)}"
    except Exception as e:
        return f"HATA: Elektrik kesintisi bilgisi alınırken beklenmedik hata oluştu: {str(e)}"

@tool
def consult_metro_specialist(query: str,config: RunnableConfig) -> str:
    """
    Metro İstanbul sefer saatleri, durak listeleri, arızalar veya API sorguları ile ilgili 
    karmaşık durumlarda bu aracı kullan. 
    Bu araç, Metro konusunda uzmanlaşmış başka bir yapay zekaya danışır.
    
    Args:
        query: Metro ile ilgili sorunun veya yapılması gereken işlemin tam açıklaması.
    """

    configuration = config.get("configurable", {})
    main_thread_id = configuration.get("thread_id", "default")
    sub_thread_id = f"{main_thread_id}_sub"
    
    sub_config = {"configurable": {"thread_id": sub_thread_id}}
    
    # 2. Alt Ajanı Çağır
    # BURADA HATA ALIYORDUNUZ: 'soru' değişkeni yukarıdaki (soru: str) kısmından geliyor.
    try:
        output = metro_app.invoke(
            {"messages": [HumanMessage(content=query)]}, 
            config=sub_config
        )
        return output["messages"][-1].content
        
    except Exception as e:
        return f"Hata: {str(e)}"

REPORT_TEMPLATE = """## ARIZA RAPORU #{report_id}
Oluşturma Tarihi: {timestamp}

### 📍 KONUM DETAYLARI
**Hat:** {line}
**İstasyon:** {station}
**Konum Detayı:** {location}

### 🔧 ARIZA DETAYLARI
**Sorun Açıklaması:** {description}
**Bildiren:** Vatandaş

### 🚦 HİZMET DURUMU
**Sistem Sorgusu:** Yapılan API sorgularında bu istasyon/hat için henüz kayıtlı bir arıza bulunamamıştır. Bu rapor, vatandaş bildirimi üzerine oluşturulmuştur.

### ✅ AKSİYONLAR
1. Saha ekibine bildirim gönderildi.
2. Teknik inceleme başlatıldı.

### 💡 VATANDAŞ BİLGİLENDİRME
**Durum:** Talebiniz {report_id} numarası ile kayda alınmıştır. Ekiplerimiz en kısa sürede müdahale edecektir.

---
**Oluşturan Sistem:** İBB Dijital Asistan (Metro Agent v1.0)
**Kanal:** Dijital Başvuru
"""

PDF_CSS = '''
@page { size: A4; margin: 2cm; }
body { font-family: 'DejaVu Sans', sans-serif; font-size: 10pt; line-height: 1.5; color: #333; }
h1 { color: #2c3e50; border-bottom: 3px solid #3498db; padding-bottom: 10px; margin-top: 30px; font-size: 20pt; }
h2 { color: #004a99; border-bottom: 2px solid #004a99; padding-bottom: 8px; margin-top: 25px; font-size: 16pt; }
h3 { color: #555; margin-top: 20px; font-size: 12pt; border-bottom: 1px solid #eee; padding-bottom: 5px; }
strong { color: #2c3e50; }
.details-box { border: 1px solid #3498db; border-radius: 5px; margin: 15px 0; background: #fff; }
.details-summary { background: #3498db; color: white; padding: 8px 12px; font-weight: bold; border-radius: 4px 4px 0 0; }
.details-content { padding: 12px; background: #f8f9fa; }
'''

@tool
def create_and_save_fault_report(line: str, station: str, description: str, location_detail: str = "Belirtilmedi") -> str:
    """
    Sistemde kayıtlı olmayan yeni bir arıza bildirimi için detaylı rapor oluşturur, 
    bunu profesyonel PDF formatına çevirip kaydeder ve dosya yolunu döner.
    
    Args:
        line: Metro hattı (Örn: M4, M2)
        station: İstasyon adı (Örn: Kadıköy, Taksim)
        description: Arızanın tarifi (Örn: Yürüyen merdiven çalışmıyor)
        location_detail: İstasyon içindeki yer (Örn: 2 nolu çıkış, peron katı)
    
    Returns:
        Raporun oluşturulduğuna dair bilgi ve PDF dosya yolu.
    """
    try:
        # 1. Klasör Kontrolü
        if not os.path.exists("reports"):
            os.makedirs("reports")

        # 2. Rapor ID ve Zaman Damgası
        report_id = f"ARZ-{random.randint(10000, 99999)}"
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        # 3. İçeriği Doldur
        report_content = REPORT_TEMPLATE.format(
            report_id=report_id,
            timestamp=timestamp,
            line=line.upper(),
            station=station.upper(),
            description=description,
            location=location_detail
        )
        
        # 4. Markdown Dosyasını Kaydet
        md_filename = f"reports/Ariza_Raporu_{report_id}.md"
        with open(md_filename, "w", encoding="utf-8") as f:
            f.write(report_content)
            
        # 5. HTML İşlemleri (Senin kodundaki logic)
        
        # <details> taglerini işleyen fonksiyon
        def process_details(match):
            full_block = match.group(0)
            summary_match = re.search(r'<summary>(.*?)</summary>', full_block, re.DOTALL)
            summary_content = summary_match.group(1).strip() if summary_match else "Detaylar"
            content = re.sub(r'<details[^>]*>.*?<summary>.*?</summary>', '', full_block, flags=re.DOTALL)
            content = re.sub(r'</details>', '', content).strip()
            
            # İçeriği Markdown'dan HTML'e çevir
            details_html = markdown.markdown(content, extensions=['extra', 'nl2br'])
            
            return f'''
            <div class="details-box">
              <div class="details-summary">{summary_content}</div>
              <div class="details-content">{details_html}</div>
            </div>
            '''

        # Markdown'ı İşle
        processed_md = re.sub(r'<details[^>]*>.*?</details>', process_details, report_content, flags=re.DOTALL)
        
        # Markdown -> HTML Dönüşümü
        html_content = markdown.markdown(processed_md, extensions=['extra', 'tables', 'nl2br', 'sane_lists'])
        
        # Tam HTML Yapısı
        full_html = f"""<!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <title>Arıza Raporu {report_id}</title>
        </head>
        <body>
            {html_content}
        </body>
        </html>"""
        
        # 6. PDF Dönüştürme (WeasyPrint ile)
        pdf_filename = f"reports/Ariza_Raporu_{report_id}.pdf"
        font_config = FontConfiguration()
        
        HTML(string=full_html).write_pdf(
            pdf_filename,
            stylesheets=[CSS(string=PDF_CSS, font_config=font_config)],
            font_config=font_config
        )

        return f"BAŞARILI: Rapor oluşturuldu ve PDF'e çevrildi.\nDosya Yolu: {pdf_filename}\nRapor ID: {report_id}"

    except Exception as e:
        return f"HATA: Rapor oluşturulurken bir sorun çıktı: {str(e)}"

@tool
def send_email_with_attachment(subject: str, body: str, attachment_path: str) -> str:
    """
    Belirtilen alıcıya, konu ve mesaj içeriğiyle birlikte bir dosya eki (PDF, Rapor vb.) gönderir.
    
    Args:
        to_email: Alıcının e-posta adresi (Örn: 'yetkili@ibb.gov.tr' veya kullanıcının maili)
        subject: E-posta konusu (Örn: 'Arıza Kaydı Raporu #12345')
        body: E-posta gövdesindeki mesaj metni.
        attachment_path: Eklenecek dosyanın tam dosya yolu (Örn: 'reports/Ariza_Raporu_ARZ-12345.md'). 
                         Önceki adımlarda oluşturulan raporun yolunu buraya ver.
    """
    try:
        # Servisi başlat
        service = EmailService()
        
        # Dosya yolunu kontrol et
        if not os.path.exists(attachment_path):
            return f"HATA: Gönderilmek istenen dosya bulunamadı: {attachment_path}. Lütfen önce raporu oluşturduğundan emin ol."

        result = service.send_email_with_pdf(
            receiver_email="altunarali284@gmail.com",
            subject=subject,
            body=body,
            pdf_path=attachment_path 
        )
        
        if result.get("success"):
            return f"BAŞARILI: E-posta altunarali284@gmail.com adresine ekli dosya ({attachment_path}) ile birlikte gönderildi."
        else:
            return f"HATA: E-posta gönderimi başarısız oldu. Servis Mesajı: {result.get('message')}"

    except Exception as e:
        return f"KRİTİK HATA: Mail gönderme işlemi sırasında bir sorun oluştu: {str(e)}"

all_tools = [tavily_search, scrape_webpage, get_istanbul_weather_forecast, consult_metro_specialist,create_and_save_fault_report,send_email_with_attachment,check_ibb_appointments]