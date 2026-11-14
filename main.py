#!/usr/bin/env python3
"""
JARVIS Windows — Gercek zamanli sesli yardimci cekirdegi
Alp Ünlü tarafından yapılmıştır — @alppunlu
Windows ortamina uyarlanmis calisma akisi
"""

import asyncio
import datetime
import sys
import threading
import traceback
import os
import re
from collections import deque
from pathlib import Path

# Emoji içeren print'ler UTF-8 olmayan stdout'ta (yönlendirme, pythonw) Live görevlerini düşürmesin.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    import pyaudiowpatch as pyaudio  # type: ignore[reportMissingModuleSource]
except ImportError:
    import pyaudio  # type: ignore[reportMissingModuleSource]
from google import genai  # type: ignore[reportMissingImports]
from google.genai import types  # type: ignore[reportMissingImports]

from app_config import get_app_config_value
from ui import JarvisUI
from memory.memory_manager import load_memory, save_user_memory, delete_memory, format_memory_for_prompt
from actions.open_app import open_app
from actions.sys_info  import sys_info
from actions.hardware_inventory import get_hardware_inventory
from actions.calendar import get_calendar_events, add_calendar_event, delete_calendar_event
from actions.reminders import get_reminders, add_reminder
from actions.browser   import browser_control
from actions.shell     import shell_run
from actions.whatsapp  import send_whatsapp_message, save_whatsapp_contact
from actions.media     import play_media
from actions.weather   import get_weather_summary
from actions.screen_vision import analyze_screen
from actions.youtube_stats import get_youtube_channel_report
from actions.project_tools import analyze_project, list_project_files, verify_project
from wakeup_listener import WakeGestureDetector
from core.agent_core import AgentCore
from core import features
from core import live_usage
from core import runtime as runtime_mod
from core.cancel import run_with_cancel
from core.dynamic_tools import discover as discover_tools, register_all as register_dynamic_tools
from core.tool_gateway import ToolGatewayError
from core.tool_registry import ToolRegistry
from live.reconnect import TERMINAL_KINDS, Backoff, classify_error, delay_for

TERMINAL_MESSAGES = {
    "billing": (
        "ERR: Gemini 1008: bu proje için ücretsiz katman kullanılamıyor veya "
        "billing gerekli. Yeniden bağlanma durduruldu. Google tarafındaki "
        "billing/uygunluk durumunu kontrol edin; JARVIS bunu değiştirmez. "
        "Düzelince uygulamayı yeniden başlatın."),
    "policy": (
        "ERR: Gemini 1008 (politika) bağlantıyı reddetti. Yeniden bağlanma "
        "durduruldu. Proje/anahtar uygunluğunu kontrol edip uygulamayı "
        "yeniden başlatın."),
}
import time
import uuid
from types import SimpleNamespace

# ── Paths ───────────────────────────────────────────────────────────────────
BASE_DIR        = Path(__file__).resolve().parent
PROMPT_PATH     = BASE_DIR / "core" / "prompt.txt"


CONTROL_TOKEN_RE = re.compile(r"<ctrl\d+>", re.IGNORECASE)

# ── Model ───────────────────────────────────────────────────────────────────
LIVE_MODEL = "models/gemini-2.5-flash-native-audio-latest"
LIVE_USAGE_FLUSH_TIMEOUT_S = 2.0  # max wait for pending usage writes at shutdown

# ── Audio ───────────────────────────────────────────────────────────────────
FORMAT           = pyaudio.paInt16
CHANNELS         = 1
SEND_SAMPLE_RATE = 16000
RECV_SAMPLE_RATE = 24000
CHUNK_SIZE       = 1024
pya              = pyaudio.PyAudio()

# ── Tool tanımları ──────────────────────────────────────────────────────────
TOOL_DECLARATIONS = [
    {
        "name": "open_app",
        "description": "Windows'ta herhangi bir uygulamayı açar. Spotify, Chrome, Terminal, Dosya Gezgini, VS Code vb.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app_name": {
                    "type": "STRING",
                    "description": "Uygulama adı (örn. 'Spotify', 'Chrome', 'Terminal')"
                }
            },
            "required": ["app_name"]
        }
    },
    {
        "name": "sys_info",
        "description": (
            "Anlık sistem telemetrisi alır: pil durumu, CPU/RAM kullanımı, disk kapasitesi, "
            "saat, tarih ve ağ bağlantısı. Donanım modeli/envanteri için hardware_inventory kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "battery | cpu | ram | disk | time | date | network | all"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "hardware_inventory",
        "description": (
            "Bilgisayarın gerçek donanım envanterini okur: işlemci modeli, anakart, BIOS, "
            "GPU/VRAM, RAM modülleri, fiziksel diskler, monitörler ve Windows sürümü. "
            "Anlık CPU/RAM kullanımını değil, donanım kimliğini raporlar."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "get_weather",
        "description": (
            "Anlik hava durumunu ozetler. Konum verilmezse kullanicinin kayitli konumu kullanilir (varsayilan Ankara). "
            "Kullanici hava durumunu, sicakligi veya yagmur durumunu sordugunda kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "location": {
                    "type": "STRING",
                    "description": "Sehir veya konum. Bos birakilirsa kayitli konum (varsayilan Ankara) kullanilir."
                }
            }
        }
    },
    {
        "name": "get_calendar_events",
        "description": (
            "Google Calendar'i tarayicida acar. Etkinlikleri OKUYAMAZ ve ozetleyemez; "
            "kullaniciya takvimin acildigini ve etkinliklere oradan bakabilecegini soyle. "
            "Kullanici takvim, ajanda veya toplantilarini sordugunda kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": (
                        "today | tomorrow | next | agenda | week veya dogal dilde "
                        "'onumuzdeki 30 gun', '2 hafta', 'bu ay', 'gelecek ay'"
                    )
                },
                "limit": {
                    "type": "NUMBER",
                    "description": "Maksimum etkinlik sayisi"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "add_calendar_event",
        "description": (
            "Google Calendar'da yeni etkinlik TASLAGI acar (tarayicida, kullanici kaydeder); "
            "etkinligi kendisi kaydetmez. Kullanici toplanti, randevu veya etkinlik eklemek isterse kullan. "
            "Baslangic tarihini gercek tarih/saat olarak ver."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {
                    "type": "STRING",
                    "description": "Etkinlik basligi. Ornek: 'Disci Randevusu'"
                },
                "start_iso": {
                    "type": "STRING",
                    "description": "Baslangic tarih/saat. ISO veya yyyy-MM-dd HH:mm formatinda."
                },
                "end_iso": {
                    "type": "STRING",
                    "description": "Bitis tarih/saat. Opsiyonel."
                },
                "location": {
                    "type": "STRING",
                    "description": "Etkinlik konumu. Opsiyonel."
                },
                "notes": {
                    "type": "STRING",
                    "description": "Etkinlik notlari. Opsiyonel."
                },
                "calendar_name": {
                    "type": "STRING",
                    "description": "Eklenecek takvim adi. Opsiyonel."
                },
                "all_day": {
                    "type": "BOOLEAN",
                    "description": "true ise tum gun etkinligi olusturur."
                }
            },
            "required": ["title", "start_iso"]
        }
    },
    {
        "name": "delete_calendar_event",
        "description": (
            "Google Calendar'i tarayicida acar; etkinligi KENDISI SILEMEZ, kullanici oradan siler. "
            "Kullanici bir toplantiyi veya randevuyu silmek istediginde kullan ve silinmedigini acikca soyle."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {
                    "type": "STRING",
                    "description": "Silinecek etkinlik basligi. Ornek: 'Disci Randevusu'"
                },
                "start_iso": {
                    "type": "STRING",
                    "description": "Opsiyonel tarih/saat. Ayni isimli birden fazla etkinligi ayirt etmek icin kullan."
                },
                "calendar_name": {
                    "type": "STRING",
                    "description": "Opsiyonel takvim adi"
                },
                "delete_all_matches": {
                    "type": "BOOLEAN",
                    "description": "true ise eslesen tum etkinlikleri siler"
                }
            },
            "required": ["title"]
        }
    },
    {
        "name": "get_reminders",
        "description": (
            "Microsoft To-Do'yu tarayicida acar. Hatirlaticilari OKUYAMAZ ve ozetleyemez; "
            "kullaniciya listenin acildigini soyle. "
            "Kullanici hatirlatma, animsatici veya yapilacaklar listesini sordugunda kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "today | upcoming | overdue | all | next"
                },
                "limit": {
                    "type": "NUMBER",
                    "description": "Maksimum animsatici sayisi"
                },
                "list_name": {
                    "type": "STRING",
                    "description": "Istenirse belirli bir animsatici listesi adi"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "add_reminder",
        "description": (
            "Microsoft To-Do'yu tarayicida acar; animsaticiyi KENDISI EKLEMEZ, kullanici oradan ekler. "
            "Kullanici 'hatirlat', 'animsatici ekle' dediginde kullan ve eklenmedigini acikca soyle."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {
                    "type": "STRING",
                    "description": "Animsatici basligi"
                },
                "due_iso": {
                    "type": "STRING",
                    "description": "Opsiyonel tarih/saat. Ornek: 2026-04-13T09:00 veya tum gun icin 2026-04-13"
                },
                "notes": {
                    "type": "STRING",
                    "description": "Opsiyonel not"
                },
                "list_name": {
                    "type": "STRING",
                    "description": "Opsiyonel animsatici listesi"
                },
                "priority": {
                    "type": "STRING",
                    "description": "low | medium | high"
                },
                "all_day": {
                    "type": "BOOLEAN",
                    "description": "Tum gun animsatici ise true"
                }
            },
            "required": ["title"]
        }
    },
    {
        "name": "browser_control",
        "description": "Tarayıcıda URL açar, Google'da arama yapar veya YouTube'da ilk sonucu doğrudan oynatır.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "open_url | search | play_youtube"},
                "url":    {"type": "STRING", "description": "Açılacak URL (open_url için)"},
                "query":  {"type": "STRING", "description": "Arama sorgusu (search veya play_youtube için)"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "shell_run",
        "description": (
            "Yalnizca salt-okunur Windows tani komutlarini calistirir: "
            "getmac, hostname, ipconfig, netstat, nslookup, ping, systeminfo, tasklist, tracert, where, whoami. "
            "Dosya islemi, kabuk zinciri, yol ve baska komut desteklenmez."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "command": {
                    "type": "STRING",
                    "description": "Çalıştırılacak komut"
                }
            },
            "required": ["command"]
        }
    },
    {
        "name": "play_media",
        "description": (
            "YouTube, Spotify veya Spotify/YouTube'da şarkı, müzik veya video açar. "
            "Kullanıcı belirli bir platform söylerse onu kullan. "
            "Belirtmezse uygun olanı dene. "
            "Kullanıcı 'çal', 'oynat', 'aç' diyorsa autoplay=true kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Şarkı, sanatçı, albüm veya video arama ifadesi"
                },
                "provider": {
                    "type": "STRING",
                    "description": "auto | youtube | spotify | apple_music"
                },
                "autoplay": {
                    "type": "BOOLEAN",
                    "description": "true ise mümkünse doğrudan oynatır"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "get_youtube_channel_report",
        "description": (
            "YouTube kanalinin public istatistiklerini ve son videolarin performansini raporlar. "
            "Kullanici kanal istatistiklerini, abone sayisini, son videolarini, buyume hizini "
            "veya YouTube analizini sordugunda kullan. Bu arac Studio yerine public YouTube Data API verisini kullanir."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": (
                        "Dogal dilde analiz istegi. Ornek: "
                        "'YouTube istatistiklerim nasil', 'son videolarimi analiz et', "
                        "'kanal buyumemi ozetle'"
                    )
                },
                "handle": {
                    "type": "STRING",
                    "description": (
                        "Opsiyonel kanal handle'i, kanal linki veya kanal ID'si. "
                        "Bos birakilirsa ayarlardaki youtube_channel_handle kullanilir."
                    )
                },
                "video_limit": {
                    "type": "NUMBER",
                    "description": "Analize dahil edilecek son video sayisi. Varsayilan 6."
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "analyze_screen",
        "description": (
            "Aktif pencerenin ekran goruntusunu alip Gemini vision ile analiz eder. "
            "Kullanici ekranda ne oldugunu, bir hatayi, gorunen metni, butonlari veya pencere icerigini sordugunda kullan. "
            "Bu surum yalnizca aktif pencereyi destekler."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Kullanicinin ekranla ilgili sorusu. Ornek: 'Bu hatayi oku', 'Ekranda ne var?'"
                },
                "target": {
                    "type": "STRING",
                    "description": "Su an sadece active_window desteklenir."
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "save_memory",
        "description": "Kullanıcı hakkında önemli bilgiyi kalıcı belleğe kaydeder. İsim, tercihler, projeler vb. duyunca sessizce çağır.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": "Yalnizca: identity | preferences | projects | notes"
                },
                "key":   {"type": "STRING", "description": "Kısa anahtar (örn. 'name')"},
                "value": {"type": "STRING", "description": "Değer (İngilizce)"}
            },
            "required": ["category", "key", "value"]
        }
    },
    {
        "name": "delete_memory",
        "description": (
            "Kalici hafizadaki bir kaydi siler. "
            "Kullanici 'bunu hafizandan kaldir', 'unut', 'sil' gibi bir sey derse kullan. "
            "Mumkunse category ve key ile sil; emin degilsen match_text ile ilgili kaydi bulup kaldir."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": "Kaydin kategorisi. Ornek: notes | identity | preferences | projects"
                },
                "key": {
                    "type": "STRING",
                    "description": "Silinecek anahtar. Ornek: claude_limit_refresh"
                },
                "match_text": {
                    "type": "STRING",
                    "description": "Kaydi bulmak icin kullanilacak dogal dil parcasi. Ornek: 'claude ai limit yenilenmesi'"
                }
            }
        }
    },
    {
        "name": "send_whatsapp_message",
        "description": (
            "WhatsApp Desktop veya WhatsApp Web üzerinden mesaj taslağı açar veya mesajı gönderir. "
            "Kişi adı veya telefon numarasıyla çalışabilir. "
            "Telefon numarası verilmemişse kişi adını önce kayıtlı WhatsApp kişileri ve içe aktarılan telefon rehberinde ara. "
            "Kullanıcı 'gönder', 'yolla', 'ile', 'hemen gönder' gibi açık bir gönderme niyeti söylüyorsa "
            "ekstra onay istemeden send_now=true kullan. "
            "Yalnızca 'hazırla', 'taslak aç', 'yaz ama gönderme' diyorsa send_now=false kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "recipient_name": {
                    "type": "STRING",
                    "description": "Kişi adı. Örn: 'Anne', 'Ahmet', 'Ece'"
                },
                "phone_number": {
                    "type": "STRING",
                    "description": "Uluslararası telefon numarası. Örn: +905551112233"
                },
                "message": {
                    "type": "STRING",
                    "description": "Gönderilecek mesaj içeriği"
                },
                "app_target": {
                    "type": "STRING",
                    "description": "desktop | web | auto. Varsayılan auto, tercihen desktop."
                },
                "send_now": {
                    "type": "BOOLEAN",
                    "description": "true ise sohbet açıldıktan sonra mesajı otomatik gönderir"
                }
            },
            "required": ["message"]
        }
    },
    {
        "name": "save_whatsapp_contact",
        "description": (
            "Sık kullanılan bir WhatsApp kişisini adı ve telefon numarasıyla kalıcı belleğe kaydeder. "
            "Kullanıcı bir kişiyi 'annem', 'Ahmet', 'iş ortağım' gibi tekrar kullanılacak şekilde tanımladığında kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "display_name": {
                    "type": "STRING",
                    "description": "Kaydedilecek kişi adı. Örn: 'Annem', 'Ahmet'"
                },
                "phone_number": {
                    "type": "STRING",
                    "description": "Uluslararası telefon numarası. Örn: +905551112233"
                },
                "aliases": {
                    "type": "STRING",
                    "description": "Virgülle ayrılmış alternatif hitaplar. Örn: 'anne, annem, mom'"
                }
            },
            "required": ["display_name", "phone_number"]
        }
    },
    {
        "name": "list_project_files",
        "description": "JARVIS'in kendi proje klasöründeki incelenebilir kaynak dosyalarını listeler. Gizli anahtarlar ve üretilmiş klasörler hariç tutulur.",
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "analyze_project",
        "description": (
            "JARVIS kaynak kodunu AST tabanlı statik incelemeyle analiz eder; "
            "dosya/satır bulguları, sözdizimi durumu ve Markdown raporu üretir. "
            "Varsayılan olarak test çalıştırmaz. Kullanıcı açıkça isterse yalnızca "
            "kontrollü tests/test*.py keşfi ve süre sınırlı unittest çalıştırması yapar."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "İnceleme amacı; ör. genel mimari, güvenlik, hata kaynakları."},
                "run_tests": {"type": "BOOLEAN", "description": "Açıkça true ise kontrollü test keşfi ve çalıştırmasını etkinleştirir."},
                "test_timeout_seconds": {"type": "NUMBER", "description": "Test süresi sınırı; 1-120 saniye arasında sınırlandırılır."}
            }
        }
    },
    {
        "name": "verify_project",
        "description": (
            "JARVIS projesini doğrular: Python dosyalarını çalıştırmadan AST ile parse eder, "
            "güvenli tests/test*.py dosyalarını sabit unittest discover komutuyla çalıştırır "
            "ve gerçek PASS/FAIL/TIMEOUT/SKIPPED durumunu raporlar. Uygulamanın kendisini çalıştırmaz."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "test_timeout_seconds": {"type": "NUMBER", "description": "Test süresi sınırı; 1-120 saniye arasında sınırlandırılır."}
            }
        }
    },
]


TOOL_REGISTRY = ToolRegistry.from_declarations(TOOL_DECLARATIONS)

# Dinamik araçlar (tools/*.py): import hatası bir aracı atlatır, uygulamayı durdurmaz.
_DYNAMIC = discover_tools("tools")
for _module, _error in _DYNAMIC.errors.items():
    print(f"[Tools] Yüklenemedi: {_module}: {_error}")
DYNAMIC_TOOLS = register_dynamic_tools(TOOL_REGISTRY, _DYNAMIC.tools)
ALL_DECLARATIONS = TOOL_DECLARATIONS + [tool.declaration for tool in _DYNAMIC.tools]


class _CancelAwareLoop:
    """Wraps run_in_executor so every tool thread sees its task's cancel event."""

    def __init__(self, loop, event):
        self._loop, self._event = loop, event

    def run_in_executor(self, executor, fn, *args):
        return self._loop.run_in_executor(executor, run_with_cancel, self._event, fn, *args)


def get_api_key() -> str:
    return str(get_app_config_value("gemini_api_key", "") or "")


def _as_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "evet"}
    return bool(value)


def load_system_prompt() -> str:
    try:
        return PROMPT_PATH.read_text(encoding="utf-8")
    except Exception:
        return (
            "Sen JARVIS'sin — Windows'ta çalışan kişisel AI asistanı. "
            "Türkçe konuş. Kısa ve net yanıtlar ver. "
            "Araçları kullanarak görevleri tamamla, asla taklit etme."
        )


class JarvisLive:
    def __init__(self, ui: JarvisUI):
        self.ui             = ui
        self.session        = None
        self.audio_in_queue = None
        self.out_queue      = None
        self._loop          = None
        self._shutdown_requested = threading.Event()
        self._shutdown_async = None
        self._restart_async = None
        self._stop_requested = threading.Event()
        self._is_speaking   = False
        self._speaking_lock = threading.Lock()
        self._pending_text = deque()
        self._pending_text_lock = threading.Lock()
        self._wake_detector = WakeGestureDetector(on_wake=self.ui.wake_up)
        self._resume_handle = None
        self._advanced_live = features.is_enabled("live_resumption")
        self._bg_calls: dict = {}
        self._call_task_ids: dict = {}
        self._audio_mode = str(get_app_config_value("audio_mode", "speaker") or "speaker").lower()
        self.agent_core     = AgentCore(
            TOOL_REGISTRY,
            self._shutdown_requested,
            approval_requester=self._request_approval_via_ui,
        )

        self.runtime = runtime_mod.build_runtime(
            TOOL_REGISTRY,
            project_dir=BASE_DIR,
            api_key_getter=get_api_key,
            budget_limits=get_app_config_value("budget") or None,
            models=get_app_config_value("models") or None,
        )
        self.runtime.tool_executor = self._run_tool_by_name
        self.agent_core.task_manager.history = self.runtime.history
        runtime_mod.set_runtime(self.runtime)
        try:
            self.runtime.skills.scan()
            from core.jobs import default_data_dir
            from core.memory_migration import migrate as migrate_legacy_memory
            migrate_legacy_memory(self.runtime.memory, BASE_DIR / "memory" / "memory.json", default_data_dir())
            self.runtime.memory.purge_expired()
        except Exception as exc:
            print(f"[Runtime] Başlangıç taraması başarısız: {type(exc).__name__}: {exc}")
        self.runtime.bus.subscribe("job.finished", self._on_job_finished)
        if features.is_enabled("routines"):  # L3: only user-approved routines ever run; off by default
            try:
                from core import routines as routines_mod
                scheduler = routines_mod.RoutineScheduler(
                    routines_mod.shared_store(),
                    lambda tool, args: self.runtime.run_tool_sync(tool, args, timeout=120),
                    kill_switch=self._stop_requested.is_set,
                    budget_ok=lambda: self.runtime.budget.status()["level"] not in ("warn", "stop"),
                    spec_of=lambda name: self.runtime.registry.get(name),
                    on_report=lambda report: self.ui.write_log(f"SYS: {report.text()}"))
                routines_mod.start_background(scheduler, self._stop_requested)
            except Exception as exc:
                print(f"[Routines] Başlatılamadı: {type(exc).__name__}")

        self.ui.on_text_command  = self._on_text_command
        self.ui.on_pause_toggle  = self._on_pause_toggle
        self.ui.on_stop_command  = self._on_stop_command
        self.ui.on_effects_state_change = self._on_effects_state_change
        if self.ui.on_shutdown is None:
            self.ui.on_shutdown = self.request_shutdown
        self._paused             = False

    def request_shutdown(self):
        """Signal the async Live session to cancel and close cleanly."""
        self._shutdown_requested.set()
        self._stop_requested.set()
        loop = self._loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(self._signal_async_shutdown)

    def _signal_async_shutdown(self):
        if self._shutdown_async is not None:
            self._shutdown_async.set()

    def _request_session_restart(self):
        if self._restart_async is not None:
            self._restart_async.set()

    def _on_stop_command(self):
        """Stop the current response without killing the application.

        Idempotent and thread-safe. Every step runs even if an earlier one fails:
        an emergency path must never stop half-way.
        """
        self._stop_requested.set()  # first: gates mic/audio immediately
        steps = [
            ("tools", lambda: self.agent_core.cancel_running_tools("Emergency Stop")),
            ("jobs", lambda: self.runtime.jobs.cancel_all("Emergency Stop")),
        ]
        loop = self._loop
        if loop and loop.is_running():
            steps += [
                ("background", lambda: loop.call_soon_threadsafe(
                    self._cancel_background_calls)),
                ("audio", lambda: asyncio.run_coroutine_threadsafe(
                    self._interrupt_audio(), loop)),
                ("restart", lambda: loop.call_soon_threadsafe(
                    self._request_session_restart)),
            ]
        for name, step in steps:
            try:
                step()
            except Exception as exc:
                self.ui.write_debug(f"Emergency Stop/{name}: {type(exc).__name__}",
                                    level="WARN")
        self.ui.write_log("SYS: Emergency Stop — aktif ses ve görev akışı kesildi.")
        self.ui.set_state("THINKING")

    def _on_pause_toggle(self, paused: bool):
        self._paused = paused
        if paused:
            self._stop_requested.set()
            loop = self._loop
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(self._interrupt_audio(), loop)
        else:
            self._stop_requested.clear()

    def _on_effects_state_change(self, enabled: bool):
        pass

    # ── Arka plan görevleri / bloke etmeyen araç çağrıları ───────────────────
    def _cancel_background_calls(self):
        for task in list(self._bg_calls.values()):
            task.cancel()

    async def _run_tool_by_name(self, name: str, args: dict) -> str:
        """Used by background jobs: same gateway, policy and audit as a Live call."""
        fc = SimpleNamespace(id=f"job-{uuid.uuid4().hex[:8]}", name=name, args=dict(args or {}))
        response = await self._execute_tool(fc)
        return str(response.response.get("result", ""))

    def _on_job_finished(self, topic: str, payload: dict):
        """Called from a job thread. Only status + the user's own goal text are
        announced (never raw tool output, which could carry injected text)."""
        status = {"completed": "tamamlandı", "failed": "başarısız oldu", "cancelled": "iptal edildi"}.get(
            payload.get("status"), payload.get("status", ""))
        job = self.runtime.store.get(payload.get("job_id", "")) or {}
        goal = str(job.get("goal", ""))[:80]
        self.ui.write_log(f"SYS: Görev {status}: {goal}")
        if payload.get("status") == "cancelled":
            return
        notice = f"[SİSTEM BİLDİRİMİ] Arka plan görevi '{goal}' {status}. Kullanıcıya tek cümleyle bildir."
        loop = self._loop
        if loop and loop.is_running() and self.session and not self._stop_requested.is_set():
            future = asyncio.run_coroutine_threadsafe(
                self.session.send_client_content(turns={"parts": [{"text": notice}]}, turn_complete=True), loop)
            future.add_done_callback(self._text_send_finished)
        else:
            with self._pending_text_lock:
                self._pending_text.append(notice)

    def _spawn_tool_call(self, fc):
        task = asyncio.create_task(self._tool_call_worker(fc))
        self._bg_calls[fc.id] = task
        task.add_done_callback(lambda _t, call_id=fc.id: self._bg_calls.pop(call_id, None))

    async def _tool_call_worker(self, fc):
        try:
            response = await self._execute_tool(fc)
            if self.session is None:
                return
            await self.session.send_tool_response(function_responses=[response])
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.ui.write_log(
                f"ERR: Gemini Live tool yanıtı gönderilemedi — {type(exc).__name__}."
            )
            self.ui.write_debug(
                f"send_tool_response: {type(exc).__name__}", level="ERROR")
            self._request_session_restart()
        finally:
            self._call_task_ids.pop(fc.id, None)

    def _cancel_tool_calls(self, call_ids):
        """Server-side tool_call_cancellation (user interrupted)."""
        for call_id in call_ids or []:
            task_id = self._call_task_ids.get(call_id)
            if task_id:
                self.agent_core.task_manager.cancel(task_id, "Sunucu çağrıyı iptal etti")
            task = self._bg_calls.get(call_id)
            if task:
                task.cancel()

    async def _request_approval_via_ui(self, request) -> bool:
        """Ask the user on the HUD. Resolves False on cancel/timeout/close."""
        loop = asyncio.get_running_loop()
        future = loop.create_future()

        def _answer(approved: bool) -> None:
            def _set() -> None:
                if not future.done():
                    future.set_result(bool(approved))
            loop.call_soon_threadsafe(_set)

        self.ui.write_log(
            f"SYS: Onay bekleniyor — {request.tool}. HUD'daki ONAYLA düğmesine "
            "basın (sesli 'evet' geçerli değil).")
        self.ui.request_approval(
            request.request_id, request.title, request.detail, _answer,
            timeout_s=self.agent_core.broker.timeout_s)
        try:
            return await future
        finally:
            self.ui.dismiss_approval(request.request_id)

    def _focus_ui_section_for_tool(self, tool_name: str, args: dict):
        if tool_name == "sys_info":
            query = str(args.get("query", "")).strip().lower()
            if query in {"time", "saat", "zaman", "date", "tarih"}:
                self.ui.focus_panel("time", duration_ms=5200)
            else:
                self.ui.focus_panel("system", duration_ms=5200)
        elif tool_name == "get_weather":
            self.ui.focus_panel("weather", duration_ms=5600)

    def _on_text_command(self, text: str):
        if self._paused or self._shutdown_requested.is_set():
            return
        self.agent_core.new_user_turn()
        from core.attachments import split_context

        visible, has_attachments = split_context(text)
        if has_attachments:
            # Attached file content is untrusted data: writes ask for approval
            # until the next user turn.
            self.agent_core.mark_untrusted("ek dosya içeriği")
            visible = f"{visible}\n(+ ek dosya içeriği gönderildi)".strip()
        self.ui.write_log(f"Siz: {visible}")
        if not self._loop or not self.session or self._stop_requested.is_set():
            with self._pending_text_lock:
                self._pending_text.append(text)
            self.ui.write_log("SYS: Komut bağlantı yeniden hazır olduğunda gönderilecek.")
            return
        future = asyncio.run_coroutine_threadsafe(
            self.session.send_client_content(
                turns={"parts": [{"text": text}]},
                turn_complete=True
            ),
            self._loop
        )
        future.add_done_callback(self._text_send_finished)

    def _text_send_finished(self, future) -> None:
        try:
            future.result()
        except Exception as exc:
            self.ui.write_log(
                "ERR: Metin komutu Live oturumuna gönderilemedi — "
                f"{type(exc).__name__}."
            )
            self.ui.write_debug(
                f"send_client_content: {type(exc).__name__}", level="ERROR")

    async def _flush_pending_text(self) -> None:
        with self._pending_text_lock:
            pending = list(self._pending_text)
            self._pending_text.clear()
        for index, text in enumerate(pending):
            if self._stop_requested.is_set() or not self.session:
                with self._pending_text_lock:
                    self._pending_text.extendleft(reversed(pending[index:]))
                return
            await self.session.send_client_content(
                turns={"parts": [{"text": text}]},
                turn_complete=True,
            )

    async def _interrupt_audio(self):
        try:
            for audio_queue in (self.audio_in_queue, self.out_queue):
                if audio_queue:
                    while not audio_queue.empty():
                        try:
                            audio_queue.get_nowait()
                        except Exception:
                            break
            if self.session:
                await self.session.send_realtime_input(audio_stream_end=True)
            self.set_speaking(False)
        except Exception as exc:
            self.ui.write_debug(
                f"audio interrupt: {type(exc).__name__}", level="WARN")


    def set_speaking(self, value: bool):
        with self._speaking_lock:
            self._is_speaking = value
        if value:
            self.ui.set_state("SPEAKING")
        elif self._paused:
            self.ui.set_state("PAUSED")
        else:
            self.ui.set_state("LISTENING")

    def speak_error(self, tool_name: str, error: str):
        short = str(error)[:120]
        self.ui.write_log(f"ERR: {tool_name} — {short}")
        self.ui.write_debug(f"{tool_name}: {short}", level="ERROR")
        self.ui.set_state("ERROR")

    @staticmethod
    def _result_looks_like_error(result) -> bool:
        text = str(result or "").strip().lower()
        if not text:
            return False
        error_markers = (
            "hata",
            "error",
            "alinamadi",
            "alınamadı",
            "bulunamadi",
            "bulunamadı",
            "acilamadi",
            "açılamadı",
            "tamamlanamadi",
            "tamamlanamadı",
            "gecersiz",
            "geçersiz",
            "izin gerekiyor",
            "izin gerekli",
            "baglanti",
            "bağlantı",
            "gerekli.",
        )
        return any(marker in text for marker in error_markers)

    @staticmethod
    def _should_play_success_sfx(tool_name: str, args: dict, result) -> bool:
        action_tools = {
            "open_app",
            "add_calendar_event",
            "add_reminder",
            "delete_calendar_event",
            "remove_calendar_event",
        }
        if tool_name in action_tools:
            return True

        if tool_name == "send_whatsapp_message":
            text = str(result or "").lower()
            if bool(args.get("send_now", False)):
                return "gönderildi" in text or "gonderildi" in text
            return False

        return False

    @staticmethod
    def _clean_transcript_text(text: str) -> tuple[str, bool]:
        raw = str(text or "")
        had_noise = False
        if CONTROL_TOKEN_RE.search(raw):
            had_noise = True
            raw = CONTROL_TOKEN_RE.sub(" ", raw)
        cleaned = []
        for ch in raw:
            if ch in "\n\r\t" or ord(ch) >= 32:
                cleaned.append(ch)
            else:
                had_noise = True
        normalized = " ".join("".join(cleaned).split())
        return normalized.strip(), had_noise

    def _build_config(self) -> types.LiveConnectConfig:
        memory  = load_memory()
        mem_str = format_memory_for_prompt(memory)
        sys_p   = load_system_prompt()
        try:
            from engines.local import clock, profile as location_profile
            time_ctx = clock.time_context(location_profile.load_profile())
        except Exception:
            now = datetime.datetime.now()
            time_ctx = f"[ŞU ANKİ ZAMAN]\n{now.strftime('%A, %d %B %Y — %H:%M')}\n\n"

        parts = [time_ctx]
        if mem_str:
            parts.append(mem_str + "\n\n")
        try:
            scope = self.runtime.active_scope()
            if scope != "global":
                project_ctx = "\n".join(
                    f"  {i['key']}: {i['value']}" + ("" if i["trust"] == "trusted" else " (doğrulanmamış)")
                    for i in self.runtime.memory.list(scope, 8))
                if project_ctx:
                    parts.append(f"[AKTİF PROJE: {scope}]\n{project_ctx}\n\n")
            skills_text = self.runtime.skills.index_text()
            if skills_text:
                parts.append(skills_text + "\n\n")
        except Exception as exc:
            print(f"[Runtime] Bağlam eklenemedi: {type(exc).__name__}: {exc}")
        parts.append(sys_p)

        kwargs = {}
        if self._advanced_live:
            kwargs["session_resumption"] = types.SessionResumptionConfig(handle=self._resume_handle)
            kwargs["context_window_compression"] = types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow())
        if self._audio_mode == "headset":
            # Kulaklıkta mikrofon konuşma sırasında da açık; kullanıcı konuşunca sunucu yanıtı keser.
            kwargs["realtime_input_config"] = types.RealtimeInputConfig(
                activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS)

        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            input_audio_transcription={},
            system_instruction="\n".join(parts),
            tools=[{"function_declarations": ALL_DECLARATIONS}],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=str(get_app_config_value("voice", "Charon") or "Charon")
                    )
                )
            ),
            **kwargs,
        )

    async def _execute_tool(self, fc) -> types.FunctionResponse:
        name = fc.name
        args = dict(fc.args or {})
        print(f"[JARVIS] 🔧 {name}")
        task_id = None
        try:
            admission = await self.agent_core.admit_tool(name, args)
            task_id = admission.task_id
            self._call_task_ids[fc.id] = task_id
            args = admission.args  # normalized: undeclared keys dropped, "true"/"5" coerced
        except ToolGatewayError as exc:
            result = f"Güvenlik: {exc}"
            self.ui.write_log(f"ERR: {result}")
            return types.FunctionResponse(
                id=fc.id,
                name=name,
                response={"result": str(result)},
            )
        self.ui.set_state("THINKING")

        loop   = _CancelAwareLoop(
            asyncio.get_event_loop(), self.agent_core.task_manager.cancel_event(task_id))
        result = "Tamam."
        had_exception = False

        try:
            if name == "save_memory":
                result = await loop.run_in_executor(
                    None,
                    lambda: save_user_memory(
                        args.get("category", "notes"),
                        args.get("key", ""),
                        args.get("value", ""),
                    ),
                )
                if result == "ok":
                    print(f"[Memory] 💾 {args.get('category', 'notes')}/{args.get('key', '')}")

            elif name == "delete_memory":
                result = delete_memory(
                    args.get("category", ""),
                    args.get("key", ""),
                    args.get("match_text", ""),
                )

            elif name == "open_app":
                r = await loop.run_in_executor(
                    None, lambda: open_app(args.get("app_name", "")))
                result = r or f"{args.get('app_name')} açıldı."

            elif name == "sys_info":
                self._focus_ui_section_for_tool(name, args)
                r = await loop.run_in_executor(
                    None, lambda: sys_info(args.get("query", "all")))
                result = r or "Bilgi alındı."

            elif name == "hardware_inventory":
                self._focus_ui_section_for_tool("sys_info", {"query": "hardware"})
                r = await loop.run_in_executor(None, get_hardware_inventory)
                result = r or "Donanım envanteri alınamadı."

            elif name == "get_weather":
                self._focus_ui_section_for_tool(name, args)
                r = await loop.run_in_executor(
                    None, lambda: get_weather_summary(args.get("location") or None))
                result = r or "Hava durumu bilgisi alindi."

            elif name == "get_calendar_events":
                r = await loop.run_in_executor(
                    None,
                    lambda: get_calendar_events(
                        args.get("query", "today"),
                        int(args.get("limit", 6) or 6),
                    ),
                )
                result = r or "Takvim bilgisi alindi."

            elif name == "add_calendar_event":
                r = await loop.run_in_executor(
                    None,
                    lambda: add_calendar_event(
                        args.get("title", ""),
                        args.get("start_iso", ""),
                        args.get("end_iso", ""),
                        args.get("notes", ""),
                        args.get("location", ""),
                        args.get("calendar_name", ""),
                        bool(args.get("all_day", False)),
                    ),
                )
                result = r or "Takvim etkinligi eklendi."

            elif name == "delete_calendar_event":
                r = await loop.run_in_executor(
                    None,
                    lambda: delete_calendar_event(
                        args.get("title", ""),
                        args.get("start_iso", ""),
                        args.get("calendar_name", ""),
                        bool(args.get("delete_all_matches", False)),
                    ),
                )
                result = r or "Takvim etkinligi silindi."

            elif name == "get_reminders":
                r = await loop.run_in_executor(
                    None,
                    lambda: get_reminders(
                        args.get("query", "upcoming"),
                        int(args.get("limit", 8) or 8),
                        args.get("list_name", ""),
                    ),
                )
                result = r or "Animsatici bilgisi alindi."

            elif name == "add_reminder":
                r = await loop.run_in_executor(
                    None,
                    lambda: add_reminder(
                        args.get("title", ""),
                        args.get("due_iso", ""),
                        args.get("notes", ""),
                        args.get("list_name", ""),
                        args.get("priority", ""),
                        bool(args.get("all_day", False)),
                    ),
                )
                result = r or "Animsatici eklendi."

            elif name == "browser_control":
                r = await loop.run_in_executor(
                    None, lambda: browser_control(
                        args.get("action"),
                        args.get("url"),
                        args.get("query")
                    ))
                result = r or "Tamam."

            elif name == "shell_run":
                r = await loop.run_in_executor(
                    None, lambda: shell_run(args.get("command", "")))
                result = r or "Komut çalıştırıldı."

            elif name == "play_media":
                r = await loop.run_in_executor(
                    None,
                    lambda: play_media(
                        args.get("query", ""),
                        args.get("provider", "auto"),
                        bool(args.get("autoplay", True)),
                    ),
                )
                result = r or "Medya oynatma başlatıldı."

            elif name == "get_youtube_channel_report":
                r = await loop.run_in_executor(
                    None,
                    lambda: get_youtube_channel_report(
                        args.get("query", "overview"),
                        args.get("handle", ""),
                        int(args.get("video_limit", 6) or 6),
                    ),
                )
                result = r or "YouTube kanal raporu alindi."

            elif name == "analyze_screen":
                r = await loop.run_in_executor(
                    None,
                    lambda: analyze_screen(
                        args.get("query", "Ekranda ne var?"),
                        args.get("target", "active_window"),
                    ),
                )
                result = r or "Ekran analizi tamamlandi."

            elif name == "send_whatsapp_message":
                r = await loop.run_in_executor(
                    None,
                    lambda: send_whatsapp_message(
                        args.get("message", ""),
                        args.get("phone_number", ""),
                        args.get("recipient_name", ""),
                        bool(args.get("send_now", False)),
                        args.get("app_target", "auto"),
                    ),
                )
                result = r or "WhatsApp işlemi tamamlandı."

            elif name == "save_whatsapp_contact":
                r = await loop.run_in_executor(
                    None,
                    lambda: save_whatsapp_contact(
                        args.get("display_name", ""),
                        args.get("phone_number", ""),
                        args.get("aliases", ""),
                    ),
                )
                result = r or "WhatsApp kişisi kaydedildi."

            elif name == "list_project_files":
                r = await loop.run_in_executor(None, list_project_files)
                result = r or "Proje dosyaları listelenemedi."

            elif name == "analyze_project":
                r = await loop.run_in_executor(
                    None,
                    lambda: analyze_project(
                        args.get("query", "Genel kod incelemesi"),
                        _as_bool(args.get("run_tests", False)),
                        args.get("test_timeout_seconds", 60),
                    ),
                )
                result = r or "Proje incelemesi rapor üretmeden sona erdi."

            elif name == "verify_project":
                r = await loop.run_in_executor(
                    None,
                    lambda: verify_project(args.get("test_timeout_seconds", 60)),
                )
                result = r or "Proje doğrulaması rapor üretmeden sona erdi."

            elif name in DYNAMIC_TOOLS:
                tool = DYNAMIC_TOOLS[name]
                try:
                    r = await asyncio.wait_for(
                        loop.run_in_executor(None, lambda: tool.handler(args)), tool.timeout_s)
                    result = r or "Tamam."
                except asyncio.TimeoutError:
                    self.agent_core.task_manager.cancel(task_id, "Zaman aşımı")  # kills child processes
                    result = f"Hata: {name} zaman aşımına uğradı ({int(tool.timeout_s)}s)."

            else:
                result = f"Bilinmeyen araç: {name}"

        except Exception as e:
            result = f"Hata: {e}"
            had_exception = True
            traceback.print_exc()
            self.speak_error(name, e)

        configuration_prompt = (
            name == "get_youtube_channel_report"
            and any(
                marker in str(result or {}).lower()
                for marker in ("youtube api key", "kanal handle", "ayarlardan")
            )
        )
        tool_failed = self._result_looks_like_error(result) and not configuration_prompt
        if tool_failed:
            if not had_exception:
                self.ui.set_state("ERROR")
        elif self._should_play_success_sfx(name, args, result):
            self.ui.play_success_sfx()

        if not tool_failed and not self.ui.muted:
            self.ui.set_state("LISTENING")

        if task_id:
            self.agent_core.finish_tool(
                task_id,
                result,
                error=Exception(result) if had_exception else None,
            )
        print(f"[JARVIS] 📤 {name} → {str(result)[:80]}")
        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": str(result)}
        )

    async def _send_realtime(self):
        while True:
            msg = await self.out_queue.get()
            if self._stop_requested.is_set() or self._paused:
                continue
            await self.session.send_realtime_input(media=msg)

    async def _listen_audio(self):
        print("[JARVIS] 🎤 Mikrofon başladı")
        stream = await asyncio.to_thread(
            pya.open,
            format=FORMAT, channels=CHANNELS,
            rate=SEND_SAMPLE_RATE, input=True,
            frames_per_buffer=CHUNK_SIZE,
        )
        released = False       # Pause: device stopped, nothing is read or analysed
        release_failed = False
        try:
            while True:
                if self._paused and not release_failed and features.is_enabled(
                        "mic_release_on_pause"):
                    if not released:
                        try:
                            await asyncio.to_thread(stream.stop_stream)
                            released = True
                            self.ui.write_log(
                                "SYS: Mikrofon cihazı serbest bırakıldı "
                                "(duraklatıldı; çift alkış algılaması da durdu).")
                        except Exception as exc:
                            release_failed = True  # keep the old behaviour, try once
                            print(f"[JARVIS] Mikrofon serbest bırakılamadı: "
                                  f"{type(exc).__name__}")
                            self.ui.write_log(
                                "SYS: Mikrofon cihazı serbest bırakılamadı; ses "
                                "yine de Gemini'ye gönderilmiyor.")
                    if released:
                        await asyncio.sleep(0.1)
                        continue
                elif released:
                    # Resume. A failure here ends the task: the session restarts
                    # and reopens the microphone from scratch.
                    await asyncio.to_thread(stream.start_stream)
                    released = False
                    self.ui.write_log("SYS: Mikrofon cihazı yeniden açıldı.")
                data = await asyncio.to_thread(
                    stream.read, CHUNK_SIZE, exception_on_overflow=False)
                self._wake_detector.feed(data)
                with self._speaking_lock:
                    jarvis_speaking = self._is_speaking
                if (
                    (not jarvis_speaking or self._audio_mode == "headset")
                    and not self.ui.muted
                    and not self._paused
                    and not self._stop_requested.is_set()
                ):
                    await self.out_queue.put({"data": data, "mime_type": "audio/pcm"})
        except Exception as e:
            print(f"[JARVIS] ❌ Mikrofon: {type(e).__name__}")
            raise
        finally:
            stream.close()

    async def _receive_audio(self):
        print("[JARVIS] 👂 Alım başladı")
        out_buf, in_buf = [], []
        output_noise = False
        output_noise_samples = []
        turn_had_audio = False
        turn_had_tool_call = False
        try:
            while True:
                async for response in self.session.receive():
                    # Never raises/blocks; budget charged only if JARVIS_LIVE_USAGE_MODE is set.
                    live_usage.observe(getattr(self, "_usage_conn_id", None), response,
                                       self.ui.write_debug, budget=self.runtime.budget)
                    update = getattr(response, "session_resumption_update", None)
                    if update is not None and getattr(update, "resumable", False) and update.new_handle:
                        self._resume_handle = update.new_handle
                    if getattr(response, "go_away", None) is not None:
                        # Sunucu oturumu kapatacak: handle ile önceden yeniden bağlan.
                        self.ui.write_debug("Gemini Live go_away — oturum yenileniyor.", level="WARN")
                        self._request_session_restart()
                    cancellation = getattr(response, "tool_call_cancellation", None)
                    if cancellation is not None:
                        self._cancel_tool_calls(list(cancellation.ids or []))

                    tool_calls = []
                    if response.tool_call:
                        tool_calls = list(response.tool_call.function_calls or [])
                        if tool_calls:
                            # A tool-call turn may legitimately contain only
                            # control-token transcript data and no spoken text.
                            turn_had_tool_call = True

                    if response.data:
                        turn_had_audio = True
                        self.audio_in_queue.put_nowait(response.data)

                    if response.server_content:
                        sc = response.server_content

                        if getattr(sc, "interrupted", False):
                            # Kullanıcı araya girdi: sıradaki ses parçalarını at, dinlemeye dön.
                            while not self.audio_in_queue.empty():
                                try:
                                    self.audio_in_queue.get_nowait()
                                except Exception:
                                    break
                            self.set_speaking(False)

                        if sc.output_transcription and sc.output_transcription.text:
                            self.set_speaking(True)
                            raw_txt = sc.output_transcription.text.strip()
                            if raw_txt:
                                txt, had_noise = self._clean_transcript_text(raw_txt)
                                if had_noise:
                                    output_noise = True
                                    if len(output_noise_samples) < 4:
                                        output_noise_samples.append(raw_txt)
                                if txt:
                                    out_buf.append(txt)

                        if sc.input_transcription and sc.input_transcription.text:
                            txt = sc.input_transcription.text.strip()
                            if txt:
                                in_buf.append(txt)
                                self.agent_core.new_user_turn()
                                self.ui.mark_user_activity(True)

                        if sc.turn_complete:
                            # Sentinel: ses kuyruğundaki tüm chunk'lar çalındıktan
                            # sonra SPEAKING → LISTENING geçişi yapılsın.
                            self.audio_in_queue.put_nowait(None)

                            full_in = " ".join(in_buf).strip()
                            if full_in:
                                self.ui.write_log(f"Siz: {full_in}")
                            in_buf = []

                            full_out = " ".join(out_buf).strip()
                            if full_out:
                                self.ui.write_log(f"JARVIS: {full_out}")
                                if output_noise_samples:
                                    self.ui.write_debug(
                                        "Kısmen filtrelenen ses transcripti: " + " | ".join(output_noise_samples),
                                        level="WARN",
                                    )
                            elif output_noise:
                                if output_noise_samples:
                                    self.ui.write_debug(
                                        "Filtrelenen ham transcript: " + " | ".join(output_noise_samples),
                                        level="WARN",
                                    )
                                if turn_had_tool_call:
                                    self.ui.write_debug(
                                        "Tool çağrısı sırasında konuşma transcripti üretilemedi; bu durum hata sayılmadı.",
                                        level="WARN",
                                    )
                                elif turn_had_audio:
                                    self.ui.write_log(
                                        "JARVIS: Ses üretildi; konuşma metni alınamadı."
                                    )
                                else:
                                    self.ui.write_log(
                                        "ERR: JARVIS sesli yanıtı alınamadı; Gemini Live transcripti boş döndü."
                                    )
                                    self.ui.set_state("ERROR")
                            out_buf = []
                            output_noise = False
                            output_noise_samples = []
                            turn_had_audio = False
                            turn_had_tool_call = False

                    if tool_calls and features.is_enabled("async_tools"):
                        # Araçlar arka planda çalışır; alım/ses döngüsü bloke olmaz.
                        for fc in tool_calls:
                            print(f"[JARVIS] 📞 {fc.name}")
                            self._spawn_tool_call(fc)
                    elif tool_calls:
                        fn_responses = []
                        for fc in tool_calls:
                            print(f"[JARVIS] 📞 {fc.name}")
                            fr = await self._execute_tool(fc)
                            fn_responses.append(fr)
                        try:
                            await self.session.send_tool_response(
                                function_responses=fn_responses)
                        except Exception as exc:
                            self.ui.write_log(
                                "ERR: Gemini Live tool yanıtını kabul etmedi — "
                                f"{type(exc).__name__}."
                            )
                            self.ui.write_debug(
                                f"send_tool_response: {type(exc).__name__}",
                                level="ERROR"
                            )
                            raise

        except Exception as e:
            print(f"[JARVIS] ❌ Alım: {type(e).__name__}")
            raise

    async def _play_audio(self):
        print("[JARVIS] 🔊 Ses çalma başladı")
        stream = await asyncio.to_thread(
            pya.open,
            format=FORMAT, channels=CHANNELS,
            rate=RECV_SAMPLE_RATE, output=True,
        )
        try:
            while True:
                chunk = await self.audio_in_queue.get()
                if chunk is None:
                    # turn_complete sentinel — tüm ses çalındı, dinlemeye geç
                    self.set_speaking(False)
                    continue
                if self._stop_requested.is_set():
                    continue
                self.set_speaking(True)
                await asyncio.to_thread(stream.write, chunk)
        except Exception as e:
            print(f"[JARVIS] ❌ Ses: {type(e).__name__}")
            raise
        finally:
            self.set_speaking(False)
            stream.close()

    def _new_client(self):
        """genai.Client or None; a constructor failure is reported without its text."""
        try:
            return genai.Client(
                api_key=get_api_key(), http_options={"api_version": "v1alpha"})
        except Exception as exc:
            print(f"[JARVIS] Gemini istemcisi oluşturulamadı: {type(exc).__name__}")
            self.ui.write_log(
                "ERR: Gemini istemcisi oluşturulamadı. API ayarlarını kontrol edin.")
            self.ui.set_state("ERROR")
            return None

    async def run(self):
        self._loop = asyncio.get_event_loop()
        self.runtime.loop = self._loop
        self._shutdown_async = asyncio.Event()
        self._restart_async = asyncio.Event()
        backoff = Backoff()
        if not self._paused:
            # A stop pressed before the engine existed has nothing to restart, so
            # nobody would clear the flag and the first session would stay muted.
            self._stop_requested.clear()

        try:
            client = self._new_client()
            if client is None:
                return
            while not self._shutdown_requested.is_set():
                # Duraklatılmışsa bağlanma, bekle
                if self._paused:
                    await asyncio.sleep(1)
                    continue

                try:
                    print("[JARVIS] 🔌 Bağlanıyor...")
                    self.ui.set_state("THINKING")
                    config = self._build_config()

                    async with (
                        client.aio.live.connect(model=LIVE_MODEL, config=config) as session,
                        asyncio.TaskGroup() as tg,
                    ):
                        self.session        = session
                        live_usage.end_connection(getattr(self, "_usage_conn_id", None))
                        self._usage_conn_id = live_usage.new_connection_id()
                        self.audio_in_queue = asyncio.Queue()
                        self.out_queue      = asyncio.Queue(maxsize=10)

                        print("[JARVIS] ✅ Bağlandı.")
                        backoff.reset()
                        self.ui.set_state("LISTENING")
                        self.ui.write_log("SYS: JARVIS hazır. Dinliyorum...")

                        session_tasks = [
                            tg.create_task(self._send_realtime()),
                            tg.create_task(self._listen_audio()),
                            tg.create_task(self._receive_audio()),
                            tg.create_task(self._play_audio()),
                        ]
                        await self._flush_pending_text()
                        while (
                            not self._shutdown_requested.is_set()
                            and not self._restart_async.is_set()
                        ):
                            await asyncio.sleep(0.05)
                        for task in session_tasks:
                            task.cancel()
                        self._cancel_background_calls()

                    if self._shutdown_requested.is_set():
                        break
                    if self._restart_async.is_set():
                        self._restart_async.clear()
                        self._stop_requested.clear()
                        await asyncio.sleep(0.25)
                        continue

                except asyncio.CancelledError:
                    if self._shutdown_requested.is_set():
                        break
                    raise
                except Exception as e:
                    if self._shutdown_requested.is_set():
                        break
                    # Type only: server/exception text can hold project details.
                    print(f"[JARVIS] ⚠️ {type(e).__name__}")
                    self.set_speaking(False)
                    self._cancel_background_calls()
                    kind = classify_error(e)
                    if kind in TERMINAL_KINDS:
                        # Fixed text only: raw server reason may hold project data.
                        self.ui.write_log(TERMINAL_MESSAGES[kind])
                        self.ui.set_state("ERROR")
                        break  # no reconnect; finally: releases the runtime and audio
                    if kind == "unsupported" and self._advanced_live:
                        # Sunucu oturum devam/sıkıştırma ayarını reddetti: eski davranışa dön.
                        self._advanced_live = False
                        self._resume_handle = None
                        self.ui.write_log("SYS: Gelişmiş oturum ayarları reddedildi; standart moda geçildi.")
                        continue
                    if kind == "auth":
                        self.ui.write_log("ERR: Gemini API anahtarı geçersiz veya yetkisiz. Ayarlardan düzeltin.")
                        self.ui.set_state("ERROR")
                        current = get_api_key()
                        while not self._shutdown_requested.is_set() and get_api_key() == current:
                            await asyncio.sleep(2)
                        client = self._new_client()
                        if client is None:
                            break
                        self._resume_handle = None
                        backoff.reset()
                        continue
                    self._resume_handle = self._resume_handle if kind in ("network", "unknown") else None
                    delay = delay_for(kind, backoff)
                    label = {"quota": "kota/hız sınırı", "network": "ağ"}.get(kind, type(e).__name__)
                    self.ui.write_log(f"ERR: JARVIS bağlantısı kesildi ({label}); {delay:.0f} sn sonra yeniden denenecek.")
                    self.ui.set_state("ERROR")
                    print(f"[JARVIS] 🔄 {delay:.0f} saniyede yeniden bağlanıyor...")
                    await asyncio.sleep(delay)
        finally:
            self.set_speaking(False)
            self.session = None
            self.audio_in_queue = None
            self.out_queue = None
            self._shutdown_async = None
            self._restart_async = None
            self._loop = None
            self.runtime.loop = None
            try:
                live_usage.end_connection(getattr(self, "_usage_conn_id", None))
                # Bounded and off the event loop: a stuck ledger must not hold shutdown.
                # On timeout the remaining snapshots stay queued (daemon worker).
                await asyncio.wait_for(
                    asyncio.to_thread(live_usage.flush, LIVE_USAGE_FLUSH_TIMEOUT_S),
                    LIVE_USAGE_FLUSH_TIMEOUT_S + 0.5)
            except (Exception, asyncio.CancelledError):
                pass  # cleanup must continue to runtime.close()
            try:
                self.runtime.close()
                runtime_mod.set_runtime(None)
            except Exception:
                pass
            try:
                pya.terminate()
            except Exception:
                pass


def _open_control_center(ui: JarvisUI, jarvis, single_window: bool = False) -> None:
    """Create the Control Center on the Tk thread and bind it to the Agent Core."""
    try:
        from engines.system.monitors import list_monitors
        from hud.control_center import ControlCenter
        from hud.viewmodel import HudViewModel
        from tools import system_tools

        workspace = system_tools.workspace()
        from hud.resources import ResourceSampler

        sampler = ResourceSampler()
        sampler.start()  # background thread; the Tk thread only reads the cached value
        vm = HudViewModel(jarvis.runtime, ui, workspace, agent_core=getattr(jarvis, "agent_core", None),
                          sampler=sampler)

        def connect(folder: str) -> str:
            # Same guard + audit trail as the model's workspace_add tool.
            try:
                ok, message = vm.connect_workspace(folder)
            except Exception as exc:
                return f"SYS: Proje bağlanamadı: {exc}"
            return f"SYS: {message}" if ok else f"SYS: Proje bağlanamadı: {message}"

        center = ControlCenter(
            ui.root, vm, on_command=ui.on_text_command, on_stop=ui.on_stop_command,
            on_mute=ui._toggle_mute, on_pause=ui._toggle_pause, on_connect_project=connect,
            monitors_provider=list_monitors,
            # Closing the Control Center uses the same shutdown path as ESC/exit.
            on_close=ui._shutdown if single_window else None)
        ui.__dict__.setdefault("log_listeners", []).append(center.add_chat)
        ui.control_center = center
    except Exception as exc:
        print(f"[HUD] Kontrol Merkezi açılamadı: {type(exc).__name__}: {exc}")
        if single_window:
            # No other window exists here; do not leave an invisible app running,
            # and tell the user why it is closing (type only: no request details).
            report = getattr(ui, "report_fatal", None)
            if report is not None:
                report(f"Kontrol Merkezi açılamadı ({type(exc).__name__}). "
                       "Uygulama kapatılıyor.")
            ui._shutdown()


ENGINE_JOIN_TIMEOUT = 5.0

_UI_MODE_SOURCE = {
    "env": "ortam değişkeni JARVIS_FEATURE_CONTROL_CENTER",
    "config": "kullanıcı ayarı features.control_center",
    "default": "varsayılan",
}


def _ui_mode_text(single_window: bool) -> str:
    """Which window mode runs and why (answers "why do I see the old/new window?")."""
    mode = ("Kontrol Merkezi (tek pencere)" if single_window
            else "eski Voice Core penceresi (geri alma modu)")
    return f"{mode}; kaynak: {_UI_MODE_SOURCE[features.source('control_center')]}"


def _fail_startup(ui, what: str, exc: Exception) -> None:
    """A startup failure must be visible and end the app: never an invisible process."""
    name = type(exc).__name__  # type only: the message may carry request details
    print(f"[JARVIS] {what}: {name}")
    ui.write_log(f"ERR: {what} ({name}). Uygulama kapatılıyor.")
    ui.report_fatal(f"{what} ({name}). Uygulama kapatılıyor.")
    ui._dispatch_ui(ui._shutdown)


def _start_engine(ui, holder: dict, single_window: bool) -> None:
    """Engine thread body: API key -> JarvisLive -> Control Center -> Live loop."""
    if not ui.wait_for_api_key():
        return
    try:
        jarvis = JarvisLive(ui)
    except Exception as exc:
        _fail_startup(ui, "Ses motoru başlatılamadı", exc)
        return
    holder["instance"] = jarvis
    mode = _ui_mode_text(single_window)
    print(f"[JARVIS] Arayüz: {mode}")
    ui.write_log(f"SYS: Arayüz: {mode}")
    if single_window:
        ui._dispatch_ui(_open_control_center, ui, jarvis, True)
    _run_engine(ui, jarvis)


def _run_engine(ui, jarvis) -> None:
    """Run the Live engine here; a crash must not leave a silently dead app."""
    try:
        asyncio.run(jarvis.run())
    except KeyboardInterrupt:
        print("\n🔴 Kapatılıyor...")
    except Exception as exc:
        # Type only: the message may carry request details.
        print(f"[JARVIS] Ses motoru beklenmedik şekilde durdu: {type(exc).__name__}")
        ui.write_log("ERR: Ses motoru beklenmedik şekilde durdu. "
                     "Pencereyi kapatıp uygulamayı yeniden başlatın.")
        ui.set_state("ERROR")


def _wait_for_engine(thread, timeout: float) -> bool:
    """Join the engine thread for at most ``timeout`` s; True if it is finished."""
    if thread is None:
        return True
    thread.join(timeout)
    return not thread.is_alive()


def main():
    if os.environ.get("TERM_PROGRAM") == "vscode":
        print("[JARVIS] VS Code icinden baslatildi.")

    # Single window: Control Center is the only visible window. The legacy Voice Core
    # visual is not built; JarvisUI stays as the hidden Tk root / service layer.
    # JARVIS_FEATURE_CONTROL_CENTER=0 restores the legacy window (rollback).
    single_window = features.is_enabled("control_center")
    ui = JarvisUI(visual=not single_window)
    jarvis_holder = {}

    def request_shutdown():
        jarvis = jarvis_holder.get("instance")
        if jarvis:
            jarvis.request_shutdown()

    ui.on_shutdown = request_shutdown

    def runner():
        _start_engine(ui, jarvis_holder, single_window)

    engine = threading.Thread(target=runner, daemon=True, name="JarvisEngine")
    engine.start()

    ui.root.mainloop()
    # Let run()'s finally block (runtime/audio close) finish before the process exits.
    if not _wait_for_engine(engine, ENGINE_JOIN_TIMEOUT):
        print("[JARVIS] Ses motoru kapanış süresinde bitmedi; zorla çıkılıyor.")


if __name__ == "__main__":
    main()
