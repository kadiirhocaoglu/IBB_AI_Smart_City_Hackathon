import asyncio
import logging
import os
from langchain_core.tools import tool
from playwright.async_api import async_playwright
import ddddocr
from PIL import Image

# --- 1. PILLOW UYUMLULUK DÜZELTMESİ ---
if not hasattr(Image, 'ANTIALIAS'):
    Image.ANTIALIAS = Image.LANCZOS

# --- LOGGING AYARLARI ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s',
    datefmt='%H:%M:%S'
)

class IBBRandevuBot:
    """
    İBB Sağlık Randevu Otomasyonu
    Orijinal 'appointment_bot.py' mantığını (Seen Options Filter) kullanır.
    """
    def __init__(self, headless=False):
        self.headless = headless
        self.base_url = "https://saglikrandevu.ibb.gov.tr/STM/Home/Login/"
        self.ocr = ddddocr.DdddOcr()
        logging.info("IBB Appointment Bot initialized.")

    async def login(self, page, user_data, max_retries=15):
        """Giriş işlemleri (Orijinal koddaki gibi)."""
        for attempt in range(1, max_retries + 1):
            logging.info(f"Giriş Denemesi {attempt}/{max_retries}")
            
            try:
                await page.goto(self.base_url, timeout=60000)
                await page.wait_for_load_state("networkidle")
            except:
                logging.warning("Timeout, tekrar deneniyor...")
                continue

            # Form Doldurma
            await page.fill("#idnumber", user_data['tc'])
            await page.click("#phonenumber")
            await page.type("#phonenumber", user_data['tel'], delay=30)
            await page.fill("#fathername", user_data['baba_adi'])
            await page.fill("#birthyear", user_data['dogum_tarihi'])

            # Captcha
            try:
                await page.wait_for_selector(".overlayLoading", state="hidden", timeout=5000)
            except: pass

            try:
                captcha_element = await page.wait_for_selector("#SecureImage", timeout=10000)
            except: continue
            
            if attempt > 1:
                await captcha_element.click()
                await page.wait_for_timeout(1500)

            await page.wait_for_timeout(500)
            captcha_screenshot = await captcha_element.screenshot()
            captcha_text = self.ocr.classification(captcha_screenshot)
            captcha_text = "".join(c for c in str(captcha_text) if c.isalnum())
            
            if len(captcha_text) < 5:
                captcha_screenshot = await captcha_element.screenshot()
                captcha_text = self.ocr.classification(captcha_screenshot)
                captcha_text = "".join(c for c in str(captcha_text) if c.isalnum())

            logging.info(f"Captcha: {captcha_text}")
            await page.fill("#securitycode", captcha_text)
            await page.check("#kvkkchkbox")

            # Giriş Butonu
            try:
                await page.wait_for_selector(".overlayLoading", state="hidden", timeout=2000)
            except: pass
            
            await page.click("#login")
            await page.wait_for_timeout(3000)
            
            if "Home/Index" in page.url or "Index2" in page.url:
                logging.info("Giriş Başarılı.")
                return True
            
            # Hata Kontrolü
            if await page.locator(".alert-danger, .validation-summary-errors").is_visible():
                continue
            
        return False

    async def get_options(self, page):
        """Sayfadaki seçenekleri tarar."""
        # Yükleme ekranının gitmesini bekle
        try:
            await page.wait_for_selector(".overlayLoading", state="hidden", timeout=5000)
        except: pass
        
        await page.wait_for_timeout(1000)
        
        # Orijinal koddaki selector sırası
        selectors = [
            "ul.SaatListesi li",
            "ul.GunListesi li",
            "ul.BransListesi li",
            ".tiles li a",
            ".mt-element-ribbon", # Ekran görüntüsündeki sarı kutular için ekstra
            "a.ProButton"
        ]

        options = []
        for selector in selectors:
            items = page.locator(selector)
            count = await items.count()
            if count > 0:
                temp_options = []
                for i in range(count):
                    try:
                        text = await items.nth(i).inner_text()
                        clean_text = " ".join(text.split()).strip()
                        if clean_text and not any(x in clean_text.lower() for x in ["anasayfa", "çıkış", "randevularım", "filtrele"]):
                            if len(clean_text) < 200:
                                temp_options.append(clean_text)
                    except:
                        continue
                
                if temp_options:
                    options = temp_options
                    break # En uygun listeyi bulunca çık
                    
        return sorted(list(set(options))) if options else []

    async def select_item(self, page, target_name, options):
        """Hedefi bulur, tıklar ve sayfanın DEĞİŞMESİNİ bekler."""
        target = None
        for opt in options:
            if target_name.lower() in opt.lower():
                target = opt
                break
        
        if target:
            logging.info(f"Seçiliyor: '{target}'")
            
            # Tıklama öncesi URL veya sayfa durumunu kaydet
            try:
                await page.get_by_text(target).first.click()
            except:
                # Bazen text içinde span vardır, css ile deneriz
                logging.info("Normal tık başarısız, JS click deneniyor...")
                element = page.get_by_text(target).first
                await element.evaluate("node => node.click()")

            # Tıklama sonrası yükleme ekranını bekle (KRİTİK)
            logging.info("Sayfa yükleniyor bekleniyor...")
            try:
                await page.wait_for_selector(".overlayLoading", state="visible", timeout=2000)
                await page.wait_for_selector(".overlayLoading", state="hidden", timeout=10000)
            except:
                await page.wait_for_timeout(3000) # Overlay yakalayamazsa manuel bekle
            
            return target
        return None

    async def run_agent_flow(self, user_data, target_branch, target_doctor=None):
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=self.headless,
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"]
            )
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                viewport={'width': 1280, 'height': 800}
            )
            page = await context.new_page()
            
            try:
                # 1. GİRİŞ
                if not await self.login(page, user_data):
                    return "Giriş Başarısız."

                # Görülen seçenekleri takip et (Orijinal Bot Mantığı)
                all_seen_options = set()

                # 2. BRANŞLARI ÇEK
                logging.info("Branşlar taranıyor...")
                branches = await self.get_options(page)
                if not branches: return "Branş listesi boş."
                
                all_seen_options.update(branches) # Branşları hafızaya at

                # 3. BRANŞ SEÇ
                selected_branch = await self.select_item(page, target_branch, branches)
                if not selected_branch:
                    return f"'{target_branch}' bulunamadı. Mevcutlar: {', '.join(branches[:10])}..."

                # 4. DOKTORLARI ÇEK (FİLTRELİ)
                logging.info("Doktor listesi taranıyor...")
                
                # Döngü ile yeni listenin gelmesini bekle (Retry Logic)
                doctors = []
                for _ in range(5): # 5 saniye boyunca dene
                    raw_options = await self.get_options(page)
                    # Sadece YENİ olanları al (Branş isimlerini filtrele)
                    new_items = [o for o in raw_options if o not in all_seen_options]
                    
                    if new_items:
                        doctors = new_items
                        break
                    await page.wait_for_timeout(1000)

                if not doctors:
                    return f"'{selected_branch}' seçildi ancak doktor listesi yüklenmedi (Hâlâ branşlar görünüyor olabilir)."
                
                # Doktorları da hafızaya at
                all_seen_options.update(doctors)

                # DOKTOR BELİRTİLMEMİŞSE LİSTELE
                if not target_doctor:
                    results = []
                    for doc in doctors:
                        status = "DOLU" if "Dolu" in doc else "MÜSAİT"
                        clean_name = doc.replace("Dolu", "").replace("Boş", "").strip().split('\n')[0]
                        results.append(f"- {clean_name} [{status}]")
                    return f"**'{selected_branch}' Branşındaki Doktorlar:**\n" + "\n".join(results)

                # 5. DOKTOR SEÇ
                selected_doctor = await self.select_item(page, target_doctor, doctors)
                if not selected_doctor:
                     return f"'{target_doctor}' bulunamadı. Mevcut: {', '.join(doctors[:5])}..."

                # 6. SAATLERİ ÇEK (FİLTRELİ)
                logging.info("Saatler taranıyor...")
                times = []
                for _ in range(3):
                    raw_options = await self.get_options(page)
                    new_items = [o for o in raw_options if o not in all_seen_options]
                    if new_items:
                        times = new_items
                        break
                    await page.wait_for_timeout(1000)

                if not times:
                    return f"'{selected_doctor}' için saat bulunamadı."

                available_times = [t.replace("Boş", "").strip() for t in times if "Dolu" not in t]
                
                if not available_times:
                    return f"⚠️ '{selected_doctor}' için tüm saatler DOLU."
                
                return f"✅ **'{selected_doctor}' İçin Müsait Saatler:**\n" + ", ".join(available_times)

            except Exception as e:
                logging.error(f"Hata: {str(e)}")
                return f"İşlem Hatası: {str(e)}"
            finally:
                await browser.close()

@tool
def check_ibb_appointments(
    tc: str, phone: str, father_name: str, birth_date: str, target_branch: str, target_doctor: str = None
) -> str:
    """İBB Sağlık Randevu Sistemi Aracı."""
    bot = IBBRandevuBot(headless=False)
    user_data = {'tc': tc, 'tel': phone, 'baba_adi': father_name, 'dogum_tarihi': birth_date}

    try:
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
        if loop.is_running():
            import nest_asyncio
            nest_asyncio.apply()
            return loop.run_until_complete(bot.run_agent_flow(user_data, target_branch, target_doctor))
        else:
            return loop.run_until_complete(bot.run_agent_flow(user_data, target_branch, target_doctor))
    except Exception as e:
        return f"Tool Hatası: {str(e)}"