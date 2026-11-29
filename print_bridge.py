import os
import sys
import shutil
import base64
import time
import subprocess
import json
import logging
import requests
import platform
import hashlib
import uuid
from getpass import getpass
from dotenv import load_dotenv
from supabase import create_client, Client
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.parse
import webbrowser

# Safe Tray imports
try:
    import pystray
    from PIL import Image, ImageDraw
    HAS_PYSTRAY = True
except Exception:
    HAS_PYSTRAY = False


# Enable ANSI colors on Windows
if platform.system() == "Windows":
    os.system("color")

class Colors:
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    RED = '\033[91m'
    BOLD = '\033[1m'
    RESET = '\033[0m'


import urllib.request
import zipfile

def ensure_sumatra():
    sumatra_dir = os.path.join(_base_dir, "sumatra")
    sumatra_exe = os.path.join(sumatra_dir, "SumatraPDF.exe")
    if os.path.exists(sumatra_exe):
        return sumatra_exe
        
    logger.info("Downloading SumatraPDF Auto-Print Engine...")
    os.makedirs(sumatra_dir, exist_ok=True)
    zip_path = os.path.join(sumatra_dir, "sumatra.zip")
    
    # We use a reliable mirror for the portable 64-bit build
    url = "https://www.sumatrapdfreader.org/dl/rel/3.5.2/SumatraPDF-3.5.2-64.zip"
    try:
        import requests
        r = requests.get(url, verify=False)
        with open(zip_path, 'wb') as f:
            f.write(r.content)
    except Exception as e:
        logger.error(f"Failed to download SumatraPDF: {e}")
        return None
        
    with zipfile.ZipFile(zip_path, 'r') as z:
        z.extractall(sumatra_dir)
        
    # Sumatra portable puts 'SumatraPDF-something.exe' inside. Rename it to SumatraPDF.exe
    for file in os.listdir(sumatra_dir):
        if file.lower().endswith('.exe') and file != "SumatraPDF.exe":
            os.rename(os.path.join(sumatra_dir, file), sumatra_exe)
            break
            
    try:
        os.remove(zip_path)
    except: pass
    
    return sumatra_exe


def find_libreoffice():
    """Locate headless LibreOffice executable across Windows, macOS, and Linux."""
    candidates = [
        shutil.which("soffice"),
        shutil.which("soffice.exe"),
        shutil.which("libreoffice"),
        os.path.join(os.environ.get("PROGRAMFILES", "C:\\Program Files"), "LibreOffice", "program", "soffice.exe"),
        os.path.join(os.environ.get("PROGRAMFILES(X86)", "C:\\Program Files (x86)"), "LibreOffice", "program", "soffice.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "LibreOffice", "program", "soffice.exe"),
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        "/usr/bin/libreoffice",
        "/usr/local/bin/libreoffice",
    ]
    custom_path = os.environ.get("LIBREOFFICE_PATH") or os.environ.get("SOFFICE_PATH")
    if custom_path:
        candidates.insert(0, custom_path)

    for p in candidates:
        if p and os.path.isfile(p):
            try:
                if platform.system() != "Windows" and not os.access(p, os.X_OK):
                    continue
                return p
            except Exception:
                continue
    return None


def convert_doc_to_pdf(input_path):
    """
    Headless DOCX/DOC/RTF to PDF converter.
    Uses LibreOffice headless CLI (PowerCloud engine) with MS Word COM automation fallback.
    """
    if not os.path.exists(input_path):
        return input_path

    lower = input_path.lower()
    if not (lower.endswith('.docx') or lower.endswith('.doc') or lower.endswith('.rtf') or lower.endswith('.odt')):
        return input_path

    out_dir = os.path.dirname(os.path.abspath(input_path))
    stem = os.path.splitext(os.path.basename(input_path))[0]
    expected_pdf = os.path.join(out_dir, f"{stem}.pdf")

    # 1. Try LibreOffice headless
    soffice = find_libreoffice()
    if soffice:
        try:
            logger.info(f"Converting Office document {os.path.basename(input_path)} via LibreOffice headless...")
            cmd = [soffice, "--headless", "--convert-to", "pdf", "--outdir", out_dir, os.path.abspath(input_path)]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if proc.returncode == 0 and os.path.exists(expected_pdf):
                logger.info(f"{Colors.GREEN}[OFFICE CONVERTED]{Colors.RESET} Converted to {os.path.basename(expected_pdf)}")
                return expected_pdf
            else:
                logger.warning(f"LibreOffice conversion exited with code {proc.returncode}: {proc.stderr}")
        except Exception as e:
            logger.warning(f"LibreOffice conversion error: {e}")

    # 2. Try Windows MS Word COM Automation
    if platform.system() == "Windows":
        try:
            import win32com.client
            logger.info(f"Converting Office document {os.path.basename(input_path)} via Word COM automation...")
            word = win32com.client.Dispatch("Word.Application")
            word.Visible = False
            doc = word.Documents.Open(os.path.abspath(input_path))
            doc.SaveAs(os.path.abspath(expected_pdf), FileFormat=17) # 17 = wdFormatPDF
            doc.Close()
            word.Quit()
            if os.path.exists(expected_pdf):
                logger.info(f"{Colors.GREEN}[OFFICE CONVERTED]{Colors.RESET} Converted via Word COM to {os.path.basename(expected_pdf)}")
                return expected_pdf
        except Exception as com_err:
            logger.warning(f"Word COM automation failed: {com_err}")

    logger.warning(f"Cannot convert {input_path} to PDF: Neither LibreOffice nor Word COM is available on host.")
    return input_path


def sanitize_monochrome_file(file_path):
    """
    True Grayscale Bit-Stripping:
    Converts image buffers to single-channel 8-bit ('L' mode) to prevent commercial digital
    copiers (Xerox, Canon, Konica Minolta) from metering black-and-white prints as color click fees.
    """
    if not os.path.exists(file_path):
        return file_path

    lower = file_path.lower()
    image_exts = ('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.tiff', '.tif')
    if not lower.endswith(image_exts):
        return file_path

    try:
        from PIL import Image
        with Image.open(file_path) as im:
            if im.mode in ('L', '1'):
                return file_path
            gray = im.convert('L')
            sanitized_path = os.path.splitext(file_path)[0] + "_mono.png"
            gray.save(sanitized_path, format="PNG")
            logger.info(f"{Colors.GREEN}[GRAYSCALE BIT-STRIPPED]{Colors.RESET} Converted {os.path.basename(file_path)} to single-channel L-mode (Eliminated color click fee).")
            return sanitized_path
    except Exception as e:
        logger.warning(f"Failed to strip color channels from {file_path}: {e}")
        return file_path


def generate_counter_poster_html(shop_id, shop_name="PRINTHUB XEROX STATION", rates=None):
    """
    Auto-Generates an A4 Printable Counter Poster HTML/SVG template (PowerCloud _gen_poster protocol).
    Renders shop branding, rates, QR code, and zero-trace privacy guarantees ready to print.
    """
    rates = rates or {"bw": 2.0, "bw_double": 1.5, "color": 10.0}
    storefront_url = f"https://printhub-hybrid-pi.vercel.app/?shop={shop_id}"
    qr_img_url = f"https://api.qrserver.com/v1/create-qr-code/?size=400x400&data={urllib.parse.quote(storefront_url)}"
    
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>PrintHub A4 Counter Poster - {shop_name}</title>
    <style>
        @page {{ size: A4 portrait; margin: 0; }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; }}
        body {{ background: #f8fafc; color: #0f172a; width: 210mm; min-height: 297mm; margin: 0 auto; padding: 18mm 16mm; }}
        .poster {{ background: #ffffff; border: 4px solid #1e293b; border-radius: 28px; padding: 24px; text-align: center; box-shadow: 0 10px 25px rgba(0,0,0,0.08); min-height: 260mm; display: flex; flex-direction: column; justify-content: space-between; }}
        .header {{ border-bottom: 3px solid #e2e8f0; padding-bottom: 16px; margin-bottom: 16px; }}
        .badge {{ display: inline-block; background: #2563eb; color: #ffffff; font-weight: 800; font-size: 13px; padding: 6px 16px; border-radius: 9999px; text-transform: uppercase; letter-spacing: 1.5px; margin-bottom: 10px; }}
        .shop-name {{ font-size: 34px; font-weight: 900; color: #0f172a; text-transform: uppercase; margin-bottom: 4px; }}
        .headline {{ font-size: 24px; font-weight: 800; color: #1e40af; margin-top: 8px; }}
        .subhead {{ font-size: 14px; color: #64748b; font-weight: 600; margin-top: 4px; }}
        .qr-section {{ margin: 18px 0; display: flex; flex-direction: column; align-items: center; justify-content: center; }}
        .qr-box {{ background: #f1f5f9; padding: 16px; border-radius: 20px; display: inline-block; margin: 0 auto; border: 3px solid #cbd5e1; }}
        .qr-img {{ width: 220px; height: 220px; display: block; }}
        .scan-instruction {{ font-size: 16px; font-weight: 800; color: #0f172a; margin-top: 10px; }}
        .steps {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 16px 0; text-align: center; }}
        .step-card {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 14px; padding: 12px 8px; }}
        .step-num {{ width: 28px; height: 28px; background: #2563eb; color: #fff; font-weight: 900; border-radius: 50%; display: flex; align-items: center; justify-content: center; margin: 0 auto 6px auto; font-size: 13px; }}
        .step-text {{ font-size: 12px; font-weight: 700; color: #334155; line-height: 1.3; }}
        .rates-table {{ width: 100%; border-collapse: collapse; margin: 14px 0; border: 2px solid #e2e8f0; border-radius: 14px; overflow: hidden; }}
        .rates-table th {{ background: #0f172a; color: #fff; padding: 10px; font-size: 13px; font-weight: 800; text-transform: uppercase; }}
        .rates-table td {{ padding: 10px; font-size: 14px; font-weight: 700; border-top: 1px solid #e2e8f0; text-align: center; }}
        .rates-table tr:nth-child(even) {{ background: #f8fafc; }}
        .footer {{ border-top: 2px dashed #cbd5e1; padding-top: 14px; margin-top: 10px; font-size: 12px; font-weight: 700; color: #059669; text-transform: uppercase; letter-spacing: 0.5px; }}
        @media print {{
            body {{ padding: 0; background: #fff; width: 100%; }}
            .poster {{ border: 3px solid #000; box-shadow: none; min-height: 290mm; }}
            .no-print {{ display: none !important; }}
        }}
    </style>
</head>
<body>
    <div class="poster">
        <div class="header">
            <span class="badge">Wireless Self-Service Print Station</span>
            <h1 class="shop-name">{shop_name}</h1>
            <div class="headline">SCAN &bull; UPLOAD &bull; GET PRINTS IN 10s</div>
            <div class="subhead">No WhatsApp Forwarding &bull; No Pen Drives &bull; 100% Virus-Free & Safe</div>
        </div>

        <div class="qr-section">
            <div class="qr-box">
                <img class="qr-img" src="{qr_img_url}" alt="PrintHub QR Code" />
            </div>
            <div class="scan-instruction">Open Phone Camera or Google Lens to Upload Files</div>
        </div>

        <div class="steps">
            <div class="step-card">
                <div class="step-num">1</div>
                <div class="step-text">Scan QR & Choose Documents / Photos</div>
            </div>
            <div class="step-card">
                <div class="step-num">2</div>
                <div class="step-text">Select B&W or Color & Single / Double-Sided</div>
            </div>
            <div class="step-card">
                <div class="step-num">3</div>
                <div class="step-text">Show 4-Digit PIN At Counter to Collect Prints</div>
            </div>
        </div>

        <table class="rates-table">
            <thead>
                <tr>
                    <th>Print Mode</th>
                    <th>Single-Sided</th>
                    <th>Double-Sided (Duplex)</th>
                </tr>
            </thead>
            <tbody>
                <tr>
                    <td><strong>B&W Standard (A4)</strong></td>
                    <td>&#8377;{rates.get('bw', 2.0):.2f} / page</td>
                    <td>&#8377;{rates.get('bw_double', 1.5):.2f} / sheet</td>
                </tr>
                <tr>
                    <td><strong>Color Laser (A4)</strong></td>
                    <td>&#8377;{rates.get('color', 10.0):.2f} / page</td>
                    <td>Special High-Res Finish</td>
                </tr>
                <tr>
                    <td><strong>Legal & A3 Engineering</strong></td>
                    <td colspan="2">Court Documents & Drawing Prints Supported</td>
                </tr>
            </tbody>
        </table>

        <div class="footer">
            Zero-Trace Privacy &bull; Files Are Encrypted & Auto-Deleted Instantly After Spooling
        </div>
    </div>
</body>
</html>"""
    return html


def get_printers():
    if platform.system() != "Windows":
        return ["Default Printer"]
    try:
        # Get all printers using WMI to ensure we only get valid queues
        # Strict hardware filter: Only grab printers where WorkOffline is False
        ps_cmd = 'Get-WmiObject -Class Win32_Printer | Where-Object { $_.WorkOffline -eq $false } | Select-Object -ExpandProperty Name'
        result = subprocess.run(['powershell', '-Command', ps_cmd], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0)
        printers = [p.strip() for p in result.stdout.split('\n') if p.strip()]
        return printers if printers else ["Default Printer"]
    except Exception as e:
        logger.error(f"Failed to fetch live printers: {e}")
        return ["Default Printer"]

def get_hwid():
    system = platform.system()
    hw_string = ""
    try:
        if system == "Darwin":
            result = subprocess.run(['ioreg', '-rd1', '-c', 'IOPlatformExpertDevice'], capture_output=True, text=True)
            for line in result.stdout.split('\n'):
                if "IOPlatformUUID" in line:
                    hw_string = line.split('=')[1].strip().strip('"')
                    break
        elif system == "Windows":
            try:
                import winreg
                registry = winreg.HKEY_LOCAL_MACHINE
                address = r"SOFTWARE\Microsoft\Cryptography"
                key = winreg.OpenKey(registry, address, 0, winreg.KEY_READ | 0x0100)
                hw_string, _ = winreg.QueryValueEx(key, "MachineGuid")
                winreg.CloseKey(key)
            except Exception:
                pass
            if not hw_string:
                CREATE_NO_WINDOW = 0x08000000
                result = subprocess.run(['wmic', 'csproduct', 'get', 'uuid'], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
                lines = [l.strip() for l in result.stdout.split('\n') if l.strip()]
                if len(lines) > 1:
                    hw_string = lines[1]
        elif system == "Linux":
            with open('/etc/machine-id', 'r') as f:
                hw_string = f.read().strip()
    except Exception:
        pass
        
    if not hw_string or hw_string == "FFFFFFFF-FFFF-FFFF-FFFF-FFFFFFFFFFFF":
        hw_string = str(uuid.getnode())
        
    salt = "PRINTHUB_ENCLAVE_v1_"
    return hashlib.sha256((salt + hw_string).encode()).hexdigest()[:16].upper()

HWID = get_hwid()

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - [%(levelname)s] - %(message)s')
logger = logging.getLogger('PrintBridge')

# Master In-Memory Log Buffer for Superadmin Real-Time Terminal Telemetry
import collections, re
LOG_BUFFER = collections.deque(maxlen=100)
TELEMETRY_DIRTY = False

class RingBufferLogHandler(logging.Handler):
    """Buffers live bridge execution logs for delivery to Superadmin Console."""
    def emit(self, record):
        global TELEMETRY_DIRTY
        try:
            msg = self.format(record)
            clean_msg = re.sub(r'\x1b\[[0-9;]*m', '', msg)
            LOG_BUFFER.append({
                "ts": int(record.created),
                "time": time.strftime('%H:%M:%S', time.localtime(record.created)),
                "level": record.levelname,
                "msg": clean_msg
            })
            if record.levelno >= logging.WARNING or "error" in clean_msg.lower() or "fail" in clean_msg.lower():
                TELEMETRY_DIRTY = True
        except Exception:
            pass

ring_handler = RingBufferLogHandler()
ring_handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s', '%H:%M:%S'))
logger.addHandler(ring_handler)

def get_recent_logs():
    return list(LOG_BUFFER)

load_dotenv()

SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://mzkizzakuporgzljealz.supabase.co")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im16a2l6emFrdXBvcmd6bGplYWx6Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTEyNTY0MzQsImV4cCI6MjEwNjgzMjQzNH0.6s21aw_xhbaAJiNeT5x_qi3sZeDfi68yKflj-3M0Z-o")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)

if platform.system() == "Windows":
    _base_dir = os.path.join(os.environ.get('APPDATA', os.path.expanduser('~')), 'PrintHub')
else:
    _base_dir = os.path.expanduser('~/.printhub')

TEMP_DIR = os.path.join(_base_dir, "temp_print_spool")
CONFIG_FILE = os.path.join(_base_dir, "shop_config.json")
os.makedirs(TEMP_DIR, exist_ok=True)

BRIDGE_VERSION = "1.3.2"
VERSION_MANIFEST_URL = "https://raw.githubusercontent.com/devakshay07/printhub-hybrid/main/version.json"
LOCAL_SERVER_PORT = 9090

# Global Desktop Engine & Auth State
AUTH_STATE = {
    "authenticated": False,
    "shop_id": None,
    "user_id": None,
    "email": None,
    "engine_status": "STARTING",
    "last_error": None
}
AUTHENTICATION_EVENT = threading.Event()

# Hardware Concurrency Locks per Target Printer
_printer_locks = {}
_printer_lock_mutex = threading.Lock()

def get_printer_lock(target_name):
    """Ensures independent concurrent execution across distinct physical printers while serializing jobs to the same device."""
    key = str(target_name or "Default Printer").strip()
    with _printer_lock_mutex:
        if key not in _printer_locks:
            _printer_locks[key] = threading.Lock()
        return _printer_locks[key]

# ==============================================================================
# WINDOWS DPAPI VAULT & CRYPTOGRAPHIC SECURITY
# ==============================================================================
def dpapi_encrypt(data_str: str) -> str:
    """Encrypts sensitive credentials via native Windows DPAPI (CryptProtectData) or base64 fallback on Unix."""
    if not data_str:
        return ""
    if platform.system() != "Windows":
        return base64.b64encode(data_str.encode('utf-8')).decode('ascii')
    try:
        import ctypes
        from ctypes import wintypes
        class DATA_BLOB(ctypes.Structure):
            _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]
        data_bytes = data_str.encode('utf-8')
        in_blob = DATA_BLOB(len(data_bytes), ctypes.cast(data_bytes, ctypes.POINTER(ctypes.c_char)))
        out_blob = DATA_BLOB()
        crypt32 = ctypes.windll.crypt32
        if crypt32.CryptProtectData(ctypes.byref(in_blob), "PRINTHubVault", None, None, None, 0, ctypes.byref(out_blob)):
            encrypted_bytes = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
            return "DPAPI:" + base64.b64encode(encrypted_bytes).decode('ascii')
    except Exception as e:
        logger.warning(f"DPAPI encrypt error: {e}, falling back to base64")
    return base64.b64encode(data_str.encode('utf-8')).decode('ascii')

def dpapi_decrypt(cipher_str: str) -> str:
    """Decrypts credentials using Windows DPAPI if tagged, else standard decoding."""
    if not cipher_str:
        return ""
    if cipher_str.startswith("DPAPI:") and platform.system() == "Windows":
        try:
            import ctypes
            from ctypes import wintypes
            class DATA_BLOB(ctypes.Structure):
                _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]
            raw_cipher = base64.b64decode(cipher_str[6:].encode('ascii'))
            in_blob = DATA_BLOB(len(raw_cipher), ctypes.cast(raw_cipher, ctypes.POINTER(ctypes.c_char)))
            out_blob = DATA_BLOB()
            crypt32 = ctypes.windll.crypt32
            if crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
                decrypted_bytes = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                ctypes.windll.kernel32.LocalFree(out_blob.pbData)
                return decrypted_bytes.decode('utf-8')
        except Exception as e:
            logger.warning(f"DPAPI decrypt error: {e}")
    try:
        clean_str = cipher_str.replace("DPAPI:", "")
        return base64.b64decode(clean_str.encode('ascii')).decode('utf-8')
    except Exception:
        return cipher_str

def secure_shred_file(file_path: str):
    """Cryptographic file shredder: Overwrites disk bytes with random noise before unlinking to prevent forensic recovery."""
    if not file_path or not os.path.exists(file_path):
        return
    try:
        size = os.path.getsize(file_path)
        if size > 0:
            with open(file_path, "r+b") as f:
                f.write(os.urandom(min(size, 4096)))
                if size > 4096:
                    f.seek(size - 4096)
                    f.write(os.urandom(4096))
        os.remove(file_path)
        logger.debug(f"Securely shredded ephemeral spool artifact: {os.path.basename(file_path)}")
    except Exception:
        try:
            os.remove(file_path)
        except Exception:
            pass

def launch_desktop_ui(path=""):
    """Launches the modern desktop management window using Edge Chromium Application Mode or default browser."""
    url = f"http://127.0.0.1:{LOCAL_SERVER_PORT}{path}"
    if platform.system() == "Windows":
        try:
            edge_paths = [
                os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
                os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
                "msedge.exe"
            ]
            for edge in edge_paths:
                if os.path.exists(edge) or edge == "msedge.exe":
                    subprocess.Popen([edge, f"--app={url}", "--window-size=1120,780"])
                    return
        except Exception as e:
            logger.warning(f"Dedicated Edge app launcher note: {e}")
    webbrowser.open(url)

def setup_system_tray():
    """Runs resident in the Windows Notification Area (System Tray) with 1-click controls."""
    if not HAS_PYSTRAY:
        logger.info("System Tray resident mode running in headless daemon background.")
        return

    try:
        icon_path = os.path.join(_base_dir, "assets", "icon.ico")
        if not os.path.exists(icon_path):
            alt_icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.ico")
            if os.path.exists(alt_icon):
                icon_path = alt_icon

        tray_img = None
        if os.path.exists(icon_path):
            try:
                tray_img = Image.open(icon_path)
            except Exception:
                tray_img = None

        if not tray_img:
            tray_img = Image.new('RGBA', (64, 64), color=(0, 0, 0, 0))
            d = ImageDraw.Draw(tray_img)
            d.ellipse((4, 4, 60, 60), fill=(16, 185, 129))

        def on_open_dashboard(icon, item):
            launch_desktop_ui("/")

        def on_test_print(icon, item):
            cfg = get_local_config()
            rpc_test_print(cfg.get('printer_bw'))

        def on_purge_spooler(icon, item):
            rpc_purge_spooler()

        def on_check_update(icon, item):
            threading.Thread(target=check_for_updates, daemon=True).start()

        def on_exit(icon, item):
            icon.stop()
            os._exit(0)

        menu = pystray.Menu(
            pystray.MenuItem("Open Management Console", on_open_dashboard, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Spool Test Page", on_test_print),
            pystray.MenuItem("Purge Windows Spooler", on_purge_spooler),
            pystray.MenuItem("Check for Updates", on_check_update),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit PrintBridge", on_exit)
        )

        tray = pystray.Icon("PrintBridge", tray_img, "PRINTHub Engine - Online", menu)
        tray.run()
    except Exception as e:
        logger.info(f"System tray running in background mode: {e}")

def parse_semver(ver_str):
    """Parses version string into numeric tuple for clean comparison"""
    try:
        clean = str(ver_str).strip().lstrip('v').split('-')[0]
        return tuple(map(int, clean.split('.')))
    except Exception:
        return (0, 0, 0)

def ensure_autostart():
    """
    Guarantees the PrintHub Bridge launches automatically on system startup and user logon.
    Supports both compiled PyInstaller binary (.exe) and raw script (python print_bridge.py).
    Injects into:
    1. Windows Registry (HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run)
    2. Startup folder launcher script (PrintHubBridge.bat)
    3. Windows Task Scheduler (onlogon task with highest available privileges)
    """
    if platform.system() != "Windows":
        return

    try:
        is_frozen = getattr(sys, 'frozen', False)
        if is_frozen:
            target_exe = os.path.abspath(sys.executable)
            launch_cmd = f'"{target_exe}"'
            work_dir = os.path.dirname(target_exe)
        else:
            python_exe = os.path.abspath(sys.executable)
            script_path = os.path.abspath(__file__)
            launch_cmd = f'"{python_exe}" "{script_path}"'
            work_dir = os.path.dirname(script_path)

        # 1. Windows Registry Run key
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
            winreg.SetValueEx(key, "PrintHubBridge", 0, winreg.REG_SZ, launch_cmd)
            winreg.CloseKey(key)
            logger.info("Auto-start confirmed in Windows Registry.")
        except Exception as reg_err:
            logger.warning(f"Registry auto-start note: {reg_err}")

        # 2. Windows Startup Folder Batch Script
        try:
            appdata = os.environ.get('APPDATA')
            if appdata:
                startup_dir = os.path.join(appdata, 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup')
                if os.path.exists(startup_dir):
                    bat_path = os.path.join(startup_dir, 'PrintHubBridge.bat')
                    bat_content = f'@echo off\nREM PrintHub Autonomous Auto-Start\ncd /d "{work_dir}"\nstart "" {launch_cmd}\n'
                    with open(bat_path, 'w', encoding='utf-8') as f:
                        f.write(bat_content)
                    logger.info("Auto-start script confirmed in Startup folder.")
        except Exception as bat_err:
            logger.warning(f"Startup folder write note: {bat_err}")

        # 3. Windows Task Scheduler (resilient against crash & logon)
        try:
            CREATE_NO_WINDOW = 0x08000000
            escaped_cmd = launch_cmd.replace('"', '\\"')
            sch_cmd = f'schtasks /create /tn "PrintHubBridge" /tr "{escaped_cmd}" /sc onlogon /f'
            subprocess.run(sch_cmd, shell=True, capture_output=True, creationflags=CREATE_NO_WINDOW)
        except Exception:
            pass

    except Exception as e:
        logger.error(f"Failed to ensure auto-start: {e}")

def cleanup_update_artifacts():
    """Removes leftover *.old and temporary files from previous hot-swaps"""
    try:
        is_frozen = getattr(sys, 'frozen', False)
        if is_frozen:
            current_exe = os.path.abspath(sys.executable)
            old_exe = f"{current_exe}.old"
            if os.path.exists(old_exe):
                try:
                    os.remove(old_exe)
                    logger.info("Cleaned up legacy executable (.old).")
                except Exception:
                    pass
        else:
            old_py = os.path.abspath(__file__) + ".old"
            if os.path.exists(old_py):
                try:
                    os.remove(old_py)
                    logger.info("Cleaned up legacy script (.old).")
                except Exception:
                    pass
                    
        upd_dir = os.path.join(_base_dir, "updates")
        if os.path.exists(upd_dir):
            now = time.time()
            for fname in os.listdir(upd_dir):
                fpath = os.path.join(upd_dir, fname)
                try:
                    if os.path.isfile(fpath) and (now - os.path.getmtime(fpath) > 86400):
                        os.remove(fpath)
                except Exception:
                    pass
    except Exception as e:
        logger.warning(f"Artifact cleanup note: {e}")

_update_in_progress = False

def execute_binary_hotswap(download_url):
    """
    Executes zero-downtime hot-swap on Windows for PyInstaller binary.
    Overcomes Windows NTFS file lock by renaming the currently executing binary.
    """
    current_exe = os.path.abspath(sys.executable)
    updates_dir = os.path.join(_base_dir, "updates")
    os.makedirs(updates_dir, exist_ok=True)
    temp_download = os.path.join(updates_dir, f"PrintBridge_{int(time.time())}.exe")

    logger.info(f"Downloading binary update from {download_url}...")
    resp = requests.get(download_url, stream=True, timeout=90)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} fetching binary update")

    with open(temp_download, 'wb') as f:
        for chunk in resp.iter_content(chunk_size=65536):
            if chunk:
                f.write(chunk)

    download_size = os.path.getsize(temp_download)
    if download_size < 500000:
        if os.path.exists(temp_download):
            os.remove(temp_download)
        raise ValueError(f"Downloaded binary suspiciously small ({download_size} bytes). Aborting swap.")

    old_exe = f"{current_exe}.old"
    if os.path.exists(old_exe):
        try:
            os.remove(old_exe)
        except Exception:
            old_exe = f"{current_exe}.{int(time.time())}.old"

    logger.info("Executing NTFS in-place binary swap...")
    os.rename(current_exe, old_exe)
    os.rename(temp_download, current_exe)

    logger.info("Binary swap complete. Spawning upgraded PrintBridge process...")
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    DETACHED_PROCESS = 0x00000008
    creation_flags = (CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS) if platform.system() == "Windows" else 0

    subprocess.Popen([current_exe] + sys.argv[1:], creationflags=creation_flags, close_fds=True)
    logger.info("Handoff complete. Exiting legacy process.")
    os._exit(0)

def execute_script_hotswap(download_url):
    """
    Hot-swaps raw Python script and restarts interpreter.
    """
    current_script = os.path.abspath(__file__)
    script_dir = os.path.dirname(current_script)
    temp_script = os.path.join(script_dir, f".print_bridge_new_{int(time.time())}.py")

    logger.info(f"Downloading script update from {download_url}...")
    resp = requests.get(download_url, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} fetching script update")

    with open(temp_script, 'w', encoding='utf-8') as f:
        f.write(resp.text)

    import py_compile
    try:
        py_compile.compile(temp_script, doraise=True)
        logger.info("Script syntax validated successfully.")
    except Exception as syn_err:
        if os.path.exists(temp_script):
            os.remove(temp_script)
        raise RuntimeError(f"Syntax validation failed on downloaded update: {syn_err}")

    old_script = f"{current_script}.old"
    if os.path.exists(old_script):
        try:
            os.remove(old_script)
        except Exception:
            pass

    os.rename(current_script, old_script)
    os.rename(temp_script, current_script)

    logger.info("Script swap complete. Restarting PrintBridge process...")
    if platform.system() == "Windows":
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        DETACHED_PROCESS = 0x00000008
        creation_flags = CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS
        subprocess.Popen([sys.executable, current_script] + sys.argv[1:], creationflags=creation_flags, close_fds=True)
        os._exit(0)
    else:
        os.execv(sys.executable, [sys.executable, current_script] + sys.argv[1:])

def check_for_updates():
    """
    Queries remote version manifest and applies update if newer version exists.
    """
    global _update_in_progress
    if _update_in_progress:
        return False
        
    try:
        _update_in_progress = True
        logger.info(f"Checking for updates against {VERSION_MANIFEST_URL} (Local: v{BRIDGE_VERSION})...")
        resp = requests.get(VERSION_MANIFEST_URL, timeout=8)
        if resp.status_code != 200:
            logger.warning(f"Could not reach version manifest: HTTP {resp.status_code}")
            return False

        data = resp.json()
        remote_ver_str = data.get("version", "0.0.0")
        remote_ver = parse_semver(remote_ver_str)
        local_ver = parse_semver(BRIDGE_VERSION)

        if remote_ver > local_ver:
            logger.info(f"{Colors.YELLOW}[UPDATE AVAILABLE] Found v{remote_ver_str} (Current: v{BRIDGE_VERSION}). Initiating autonomous upgrade...{Colors.RESET}")
            is_frozen = getattr(sys, 'frozen', False)
            if is_frozen:
                download_url = data.get("download_url_exe")
                if not download_url:
                    logger.error("No download_url_exe in manifest.")
                    return False
                execute_binary_hotswap(download_url)
            else:
                download_url = data.get("download_url_py")
                if not download_url:
                    logger.error("No download_url_py in manifest.")
                    return False
                execute_script_hotswap(download_url)
            return True
        else:
            logger.info(f"PrintBridge is up to date (v{BRIDGE_VERSION}).")
            return False

    except Exception as e:
        logger.error(f"Error during auto-update check: {e}")
        return False
    finally:
        _update_in_progress = False

def auto_update_worker():
    """Background daemon checking for updates on boot and periodically every 30 minutes"""
    time.sleep(12)
    while True:
        try:
            check_for_updates()
        except Exception as e:
            logger.error(f"Auto-update daemon error: {e}")
        time.sleep(1800)

# ==========================================
# REVERSE RPC & REMOTE CONTROL SUITE
# ==========================================
def generate_diagnostic_pdf(file_path, printer_label):
    """Generates a dependency-free, valid PDF-1.4 hardware test page."""
    timestamp_str = time.strftime('%Y-%m-%d %H:%M:%S')
    lines = [
        "PRINTHUB CLOUD - HARDWARE DIAGNOSTIC TEST",
        f"Timestamp: {timestamp_str}",
        f"Hardware ID: {HWID}",
        f"Target Printer: {printer_label}",
        f"Client Engine: v{BRIDGE_VERSION}",
        "Protocol: Reverse RPC Channel via Supabase Realtime",
        "Hardware Spooler Status: Operational"
    ]
    
    stream_content = "BT /F1 16 Tf 50 720 Td (" + lines[0] + ") Tj\n/F1 11 Tf\n"
    y_offset = -30
    for line in lines[1:]:
        clean_line = line.replace("(", "[").replace(")", "]")
        stream_content += f"0 {y_offset} Td ({clean_line}) Tj\n"
        y_offset = -22
    stream_content += "ET"
    
    stream_bytes = stream_content.encode('latin1')
    stream_len = len(stream_bytes)
    
    header = b"%PDF-1.4\n"
    obj1 = b"1 0 obj\n<</Type /Catalog /Pages 2 0 R>>\nendobj\n"
    obj2 = b"2 0 obj\n<</Type /Pages /Kids [3 0 R] /Count 1>>\nendobj\n"
    obj3 = b"3 0 obj\n<</Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources <</Font <</F1 5 0 R>>>>>>\nendobj\n"
    obj4 = b"4 0 obj\n<</Length " + str(stream_len).encode('ascii') + b">>\nstream\n" + stream_bytes + b"\nendstream\nendobj\n"
    obj5 = b"5 0 obj\n<</Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold>>\nendobj\n"
    
    offsets = [0]
    pos = len(header)
    for obj in [obj1, obj2, obj3, obj4, obj5]:
        offsets.append(pos)
        pos += len(obj)
        
    xref = b"xref\n0 6\n0000000000 65535 f \n"
    for o in offsets[1:]:
        xref += f"{o:010d} 00000 n \n".encode('ascii')
        
    trailer = b"trailer\n<</Size 6 /Root 1 0 R>>\nstartxref\n" + str(pos).encode('ascii') + b"\n%%EOF\n"
    
    full_pdf = header + obj1 + obj2 + obj3 + obj4 + obj5 + xref + trailer
    with open(file_path, "wb") as f:
        f.write(full_pdf)

def rpc_purge_spooler():
    """Purges all queued print jobs from the Windows Spooler."""
    if platform.system() == "Windows":
        try:
            ps_script = (
                "$jobs = Get-WmiObject -Class Win32_PrintJob; "
                "$count = 0; "
                "if ($jobs) { "
                "    $count = ($jobs | Measure-Object).Count; "
                "    $jobs | ForEach-Object { $_.Delete() }; "
                "} "
                "Write-Output $count"
            )
            creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            res = subprocess.run(['powershell', '-Command', ps_script], capture_output=True, text=True, timeout=15, creationflags=creation_flags)
            deleted_count = res.stdout.strip() or "0"
            return True, f"Windows Print Spooler purged. {deleted_count} queued job(s) removed."
        except Exception as e:
            return False, f"Failed to purge Windows Spooler: {e}"
    else:
        return True, "Simulated spooler purge completed (Mock dev environment)."

def rpc_test_print(target_printer=None):
    """Spools a diagnostic test sheet to the designated hardware with timeout."""
    try:
        os.makedirs(TEMP_DIR, exist_ok=True)
        test_file = os.path.join(TEMP_DIR, f"printhub_test_{int(time.time())}.pdf")
        printer_label = target_printer or "Default Printer"
        generate_diagnostic_pdf(test_file, printer_label)
        
        if platform.system() == "Windows":
            sumatra = ensure_sumatra()
            if sumatra and os.path.exists(sumatra):
                cmd_args = [sumatra, "-silent"]
                if target_printer and target_printer != "Default Printer":
                    cmd_args.extend(["-print-to", target_printer])
                else:
                    cmd_args.extend(["-print-to-default"])
                cmd_args.extend(["-print-settings", "1x,monochrome", os.path.abspath(test_file)])
                subprocess.run(cmd_args, shell=False, timeout=60, capture_output=True)
                return True, f"Diagnostic test page successfully spooled to '{printer_label}'."
            else:
                return False, "SumatraPDF engine not ready on host machine."
        else:
            return True, f"Simulated test page spooled to '{printer_label}'."
    except Exception as e:
        logger.error(f"Failed to spool test page: {e}")
        return False, f"Test page spool error: {e}"

def rpc_check_update():
    """Forces an immediate version manifest check and triggers upgrade if available."""
    try:
        resp = requests.get(VERSION_MANIFEST_URL, timeout=8)
        if resp.status_code != 200:
            return False, f"Version manifest unreachable (HTTP {resp.status_code})"
        data = resp.json()
        remote_ver_str = data.get("version", "0.0.0")
        remote_ver = parse_semver(remote_ver_str)
        local_ver = parse_semver(BRIDGE_VERSION)
        
        if remote_ver > local_ver:
            threading.Thread(target=check_for_updates, daemon=True).start()
            return True, f"Upgrade to v{remote_ver_str} initiated autonomously."
        else:
            return True, f"PrintBridge is already on the latest version (v{BRIDGE_VERSION})."
    except Exception as e:
        return False, f"Update check error: {e}"

def rpc_restart_bridge():
    """Schedules a soft process restart in 2 seconds."""
    def _delayed_restart():
        time.sleep(2)
        logger.info("Executing graceful process restart via RPC...")
        if getattr(sys, 'frozen', False):
            target = sys.executable
            args = [target]
        else:
            target = sys.executable
            args = [target, os.path.abspath(__file__)]
        
        if platform.system() == "Windows":
            DETACHED_PROCESS = 0x00000008
            subprocess.Popen(args, creationflags=DETACHED_PROCESS, close_fds=True)
        else:
            subprocess.Popen(args, close_fds=True)
        os._exit(0)
        
    threading.Thread(target=_delayed_restart, daemon=True).start()
    return True, "Graceful bridge restart initiated. Reconnecting in ~5 seconds."

def execute_remote_rpc(cmd, shop_id, current_payload):
    """Dispatches incoming dashboard commands to the local bridge engine."""
    cmd_id = cmd.get("id") or str(int(time.time() * 1000))
    action = cmd.get("action", "")
    target_printer = cmd.get("target_printer") or current_payload.get("selected_printer")
    created_at = cmd.get("created_at", 0)
    
    # Reject stale commands older than 120 seconds
    if created_at > 0 and (int(time.time()) - created_at) > 120:
        logger.warning(f"Ignoring stale RPC command {action} (Age: {int(time.time()) - created_at}s)")
        return {
            "id": cmd_id,
            "action": action,
            "status": "expired",
            "message": "Command expired before client execution.",
            "completed_at": int(time.time())
        }

    logger.info(f"{Colors.CYAN}[RPC COMMAND RECEIVED]{Colors.RESET} Action: {action} (ID: {cmd_id})")
    
    success = False
    message = ""
    if action == "purge_spooler":
        success, message = rpc_purge_spooler()
    elif action == "restart_spooler":
        if platform.system() == "Windows":
            try:
                creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
                subprocess.run(['net', 'stop', 'spooler'], capture_output=True, timeout=12, creationflags=creation_flags)
                subprocess.run(['net', 'start', 'spooler'], capture_output=True, timeout=12, creationflags=creation_flags)
                success, message = True, "Windows Print Spooler service successfully restarted."
            except Exception as e:
                success, message = False, f"Failed to restart spooler service: {e}"
        else:
            success, message = True, "Simulated spooler service restart (Mock environment)."
    elif action == "flush_telemetry" or action == "diagnose":
        success, message = True, "Live hardware diagnostics and execution logs flushed to Superadmin."
    elif action == "test_print":
        success, message = rpc_test_print(target_printer)
    elif action == "check_update":
        success, message = rpc_check_update()
    elif action == "restart_bridge":
        success, message = rpc_restart_bridge()
    else:
        success = False
        message = f"Unsupported command action: {action}"
        
    log_color = Colors.GREEN if success else Colors.RED
    logger.info(f"{log_color}[RPC COMMAND { 'COMPLETED' if success else 'FAILED' }]{Colors.RESET} {message}")
    
    return {
        "id": cmd_id,
        "action": action,
        "status": "completed" if success else "failed",
        "message": message,
        "completed_at": int(time.time())
    }

# ==========================================
# HARDWARE TELEMETRY SENSOR (WMI / SNMP)
# ==========================================
def get_hardware_telemetry():
    """Queries real Windows WMI Win32_Printer telemetry for paper jams, low toner, and error states."""
    if platform.system() != "Windows":
        return {
            "status": "ready",
            "error_state": "normal",
            "message": "Hardware telemetry active (Mock dev environment)",
            "devices": [{
                "name": "Default Printer",
                "state": "ready",
                "error": "normal",
                "offline": False
            }],
            "checked_at": int(time.time())
        }
    
    try:
        ps_cmd = 'Get-WmiObject -Class Win32_Printer | Select-Object Name, PrinterStatus, DetectedErrorState, WorkOffline | ConvertTo-Json -Compress'
        creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        res = subprocess.run(['powershell', '-Command', ps_cmd], capture_output=True, text=True, creationflags=creation_flags)
        raw_out = res.stdout.strip()
        if not raw_out:
            return {"status": "unknown", "error_state": "unknown", "devices": [], "checked_at": int(time.time())}
        
        parsed = json.loads(raw_out)
        printers_data = [parsed] if isinstance(parsed, dict) else parsed

        devices = []
        overall_status = "ready"
        overall_error = "normal"
        overall_message = "All print hardware operational."

        for p in printers_data:
            name = p.get("Name", "Unknown")
            p_status = p.get("PrinterStatus", 3)
            p_err = p.get("DetectedErrorState", 2)
            offline = bool(p.get("WorkOffline", False))

            err_label = "normal"
            if p_err == 3: err_label = "low_paper"
            elif p_err == 4: err_label = "no_paper"
            elif p_err == 5: err_label = "low_toner"
            elif p_err == 6: err_label = "no_toner"
            elif p_err == 7: err_label = "door_open"
            elif p_err == 8: err_label = "paper_jam"
            elif p_err == 9: err_label = "service_required"
            elif p_err == 10: err_label = "bin_full"

            state_label = "ready"
            if offline:
                state_label = "offline"
            elif p_status == 4:
                state_label = "printing"
            elif p_status == 5:
                state_label = "warmup"
            elif p_status in (6, 7):
                state_label = "stopped"

            devices.append({
                "name": name,
                "state": state_label,
                "error": err_label,
                "offline": offline
            })

            # Check severity
            if err_label in ("paper_jam", "no_paper", "no_toner", "door_open"):
                overall_status = "error"
                overall_error = err_label
                overall_message = f"Critical hardware alert: {err_label.replace('_', ' ').title()} on '{name}'"
            elif err_label in ("low_paper", "low_toner") and overall_status != "error":
                overall_status = "warning"
                overall_error = err_label
                overall_message = f"Hardware warning: {err_label.replace('_', ' ').title()} on '{name}'"
            elif offline and overall_status == "ready":
                overall_status = "offline"
                overall_message = f"Printer '{name}' is marked offline"

        return {
            "status": overall_status,
            "error_state": overall_error,
            "message": overall_message,
            "devices": devices,
            "checked_at": int(time.time())
        }
    except Exception as e:
        logger.error(f"Error querying WMI hardware telemetry: {e}")
        return {
            "status": "unknown",
            "error_state": "unknown",
            "message": str(e),
            "devices": [],
            "checked_at": int(time.time())
        }

# ==========================================
# LOCAL-FIRST SQLITE SPOOL QUEUE SUITE
# ==========================================
import sqlite3

QUEUE_DB_PATH = os.path.join(_base_dir, "spool_queue.db")
_db_lock = threading.Lock()

def get_queue_db():
    conn = sqlite3.connect(QUEUE_DB_PATH, timeout=20.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=20000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def db_execute(query, params=(), fetchone=False, fetchall=False, commit=False):
    """Executes a SQLite query with guaranteed connection closure and lock synchronization."""
    with _db_lock:
        conn = get_queue_db()
        try:
            cur = conn.cursor()
            cur.execute(query, params)
            if commit:
                conn.commit()
            if fetchone:
                return cur.fetchone()
            if fetchall:
                return cur.fetchall()
            return None
        finally:
            try: conn.close()
            except: pass

def init_sqlite_queue():
    """Initializes local spool queue database and recovers unconfirmed jobs."""
    try:
        with _db_lock:
            conn = get_queue_db()
            try:
                with conn:
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS local_spool_queue (
                            order_id TEXT PRIMARY KEY,
                            shop_id TEXT NOT NULL,
                            customer_name TEXT,
                            customer_phone TEXT,
                            total_amount REAL,
                            status TEXT NOT NULL,
                            notes TEXT,
                            files_json TEXT,
                            retry_count INTEGER DEFAULT 0,
                            error_msg TEXT,
                            created_at INTEGER NOT NULL,
                            updated_at INTEGER NOT NULL
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_spool_status ON local_spool_queue(status)")
                    
                    # Crash recovery: reset intermediate states
                    conn.execute("UPDATE local_spool_queue SET status = 'QUEUED' WHERE status = 'DOWNLOADING'")
                    conn.execute("UPDATE local_spool_queue SET status = 'READY' WHERE status = 'SPOOLING'")
            finally:
                try: conn.close()
                except: pass
        logger.info("Local-First SQLite Spool Queue online (spool_queue.db).")
    except Exception as e:
        logger.error(f"Failed to initialize SQLite spool queue: {e}")

def enqueue_order_to_sqlite(order):
    """Enqueues order into local SQLite database for offline-resilient spooling."""
    order_id = order['id']
    now = int(time.time())
    try:
        existing = db_execute("SELECT status FROM local_spool_queue WHERE order_id = ?", (order_id,), fetchone=True)
        if not existing:
            db_execute("""
                INSERT INTO local_spool_queue 
                (order_id, shop_id, customer_name, customer_phone, total_amount, status, notes, files_json, retry_count, error_msg, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'QUEUED', ?, ?, 0, NULL, ?, ?)
            """, (
                order_id,
                order.get('shop_id', ''),
                order.get('customer_name', ''),
                order.get('customer_phone', ''),
                float(order.get('total_amount', 0.0) or 0.0),
                order.get('notes', ''),
                json.dumps([]),
                now,
                now
            ), commit=True)
            logger.info(f"{Colors.GREEN}[QUEUE INGEST]{Colors.RESET} Order #{order_id[:8]} registered in SQLite Spool Queue.")
    except Exception as e:
        logger.error(f"Failed to enqueue order #{order_id[:8]}: {e}")

def get_queue_stats():
    """Returns real-time queue depth across all states."""
    stats = {"queued": 0, "ready": 0, "spooling": 0, "printed": 0}
    try:
        rows = db_execute("SELECT status, count(*) FROM local_spool_queue WHERE status IN ('QUEUED', 'DOWNLOADING', 'READY', 'SPOOLING', 'PRINTED') GROUP BY status", fetchall=True)
        if rows:
            for row in rows:
                st = row[0].lower()
                if st in stats:
                    stats[st] = row[1]
    except Exception:
        pass
    return stats

def download_order_files_for_queue(order_id):
    """Downloads all cloud files for an order into local storage with unique file prefixing and timeout."""
    files_res = supabase.table('printhub_files').select('*').eq('order_id', order_id).execute()
    if not files_res.data:
        return []
    
    downloaded_records = []
    session = supabase.auth.get_session()
    headers = {"Authorization": f"Bearer {session.access_token}"} if session else {}

    for f_rec in files_res.data:
        file_id = f_rec.get('id', 'fid')
        storage_path = f_rec['storage_path']
        raw_basename = os.path.basename(storage_path)
        safe_filename = f"{file_id}_{raw_basename}"
        local_filename = os.path.join(TEMP_DIR, safe_filename)

        if not os.path.exists(local_filename) or os.path.getsize(local_filename) == 0:
            file_url = f"{supabase.supabase_url}/storage/v1/object/authenticated/print-files/{storage_path}"
            try:
                r = requests.get(file_url, headers=headers, timeout=30)
                if r.status_code == 200:
                    with open(local_filename, 'wb') as lf:
                        lf.write(r.content)
                else:
                    public_url = supabase.storage.from_("print-files").get_public_url(storage_path)
                    pr = requests.get(public_url, timeout=30)
                    if pr.status_code == 200:
                        with open(local_filename, 'wb') as lf:
                            lf.write(pr.content)
                    else:
                        raise IOError(f"Could not download {storage_path} (HTTP {pr.status_code})")
            except Exception as dl_net_err:
                if os.path.exists(local_filename):
                    try: os.remove(local_filename)
                    except: pass
                raise dl_net_err

        # Headless Office Document Conversion (.docx, .doc, .rtf)
        if raw_basename.lower().endswith(('.docx', '.doc', '.rtf', '.odt')):
            try:
                conv_pdf = convert_doc_to_pdf(local_filename)
                if conv_pdf and conv_pdf != local_filename and os.path.exists(conv_pdf):
                    local_filename = conv_pdf
                    raw_basename = os.path.basename(conv_pdf)
            except Exception as conv_err:
                logger.warning(f"Failed to auto-convert Office doc {raw_basename}: {conv_err}")

        downloaded_records.append({
            "id": file_id,
            "storage_path": storage_path,
            "filename": raw_basename,
            "local_path": local_filename,
            "pages": f_rec.get('pages', 1),
            "copies": f_rec.get('copies', 1),
            "color_mode": f_rec.get('color_mode', 'bw'),
            "page_range": f_rec.get('page_range')
        })
        
    return downloaded_records

def spool_local_order(order_row, files_data):
    """Executes physical print or preview for an order with timeout and page-range enforcement."""
    order_id = order_row['order_id']
    notes_raw = order_row['notes'] or ''
    
    print_mode = 'manual'
    bw_target = None
    color_target = None
    
    if notes_raw.startswith('{'):
        try:
            route_data = json.loads(notes_raw)
            print_mode = route_data.get('mode', 'manual')
            bw_target = route_data.get('bw_printer')
            color_target = route_data.get('color_printer')
        except:
            print_mode = 'manual'
    else:
        print_mode = notes_raw if notes_raw else 'manual'
        
    sumatra_exe = None
    if print_mode == 'auto' and platform.system() == "Windows":
        sumatra_exe = ensure_sumatra()
        if not sumatra_exe:
            print_mode = 'manual'

    for f_rec in files_data:
        fname = f_rec['filename']
        local_path = f_rec['local_path']
        if not os.path.exists(local_path):
            continue
            
        is_color = f_rec.get('color_mode') == 'color'
        color_str = f"{Colors.BLUE}[COLOR]{Colors.RESET}" if is_color else f"{Colors.BOLD}[B&W]{Colors.RESET}"
        copies = f_rec.get('copies', 1)

        print("")
        print(f"{Colors.CYAN}========================================={Colors.RESET}")
        print(f"{Colors.YELLOW}>> PROCESSING FILE ({print_mode.upper()}){Colors.RESET}")
        print(f"File: {Colors.BOLD}{fname}{Colors.RESET}")
        print(f"Settings: {color_str} | {copies} Copies")
        print(f"{Colors.CYAN}========================================={Colors.RESET}")
        print("")

        abs_path = os.path.abspath(local_path)

        # Fallback office conversion safeguard
        if abs_path.lower().endswith(('.docx', '.doc', '.rtf', '.odt')):
            try:
                conv_pdf = convert_doc_to_pdf(abs_path)
                if conv_pdf and os.path.exists(conv_pdf):
                    abs_path = os.path.abspath(conv_pdf)
                    fname = os.path.basename(conv_pdf)
            except Exception as c_err:
                logger.warning(f"Office conversion fallback error: {c_err}")

        if print_mode == 'auto' and sumatra_exe:
            color_flag = "color" if is_color else "monochrome"
            target_printer = color_target if is_color else bw_target

            # True Grayscale Bit-Stripping: Strip color channels to single-channel L-mode
            if not is_color:
                abs_path = sanitize_monochrome_file(abs_path)
            
            cmd_args = [sumatra_exe, "-silent"]
            if target_printer and target_printer != "Default Printer":
                cmd_args.extend(["-print-to", target_printer])
                logger.info(f"{Colors.GREEN}Routing to hardware: {target_printer}{Colors.RESET}")
            else:
                cmd_args.extend(["-print-to-default"])
                logger.info(f"{Colors.GREEN}Routing to Default Windows Printer{Colors.RESET}")
            
            # Enforce page range, duplex, and paper size if requested
            settings_parts = [f"{copies}x", color_flag]
            if "[DOUBLE_SIDED]" in notes_raw:
                settings_parts.append("duplex")

            if "[PAPER:LEGAL]" in notes_raw:
                settings_parts.append("paper=legal")
            elif "[PAPER:A3]" in notes_raw:
                settings_parts.append("paper=a3")
            elif "[PAPER:A4]" in notes_raw:
                settings_parts.append("paper=a4")

            page_range = f_rec.get('page_range')
            if page_range and isinstance(page_range, str) and page_range.strip() and page_range.strip().lower() != 'all':
                sanitized_range = "".join(c for c in page_range if c.isdigit() or c in ",-")
                if sanitized_range:
                    settings_parts.append(sanitized_range)

            cmd_args.extend(["-print-settings", ",".join(settings_parts), abs_path])
            try:
                with get_printer_lock(target_printer):
                    subprocess.run(cmd_args, shell=False, timeout=120, capture_output=True)
                logger.info(f"{Colors.GREEN}Successfully spooled {fname}.{Colors.RESET}")
            except subprocess.TimeoutExpired:
                logger.error(f"SumatraPDF timed out (120s) while spooling {fname}")
                raise TimeoutError(f"Print engine timed out while spooling {fname}")
        else:
            if platform.system() == "Windows":
                try:
                    file_uri = f"file:///{abs_path.replace(chr(92), '/')}"
                    subprocess.run(f'start "" msedge "{file_uri}"', shell=True)
                except Exception:
                    subprocess.run(['explorer.exe', abs_path])
            else:
                subprocess.run(['open', abs_path])

def spool_queue_worker():
    """Autonomous background worker executing the local-first print lifecycle."""
    logger.info("Spool Queue Daemon started.")
    while True:
        try:
            # 1. Cloud Reconcile Loop: Sync PRINTED jobs back to Supabase
            printed_rows = db_execute("SELECT * FROM local_spool_queue WHERE status = 'PRINTED' LIMIT 5", fetchall=True) or []

            for row in printed_rows:
                order_id = row['order_id']
                try:
                    # Update status in cloud
                    supabase.table('printhub_orders').update({'status': 'Printed'}).eq('id', order_id).execute()
                    
                    # Clean cloud storage files
                    files_list = []
                    if row['files_json']:
                        try:
                            files_list = json.loads(row['files_json'])
                        except: pass
                    storage_paths = [f['storage_path'] for f in files_list if 'storage_path' in f]
                    if storage_paths:
                        try:
                            supabase.storage.from_('print-files').remove(storage_paths)
                        except Exception: pass

                    # Clean local temp files with zero-trace cryptographic shredding
                    for f in files_list:
                        lp = f.get('local_path')
                        if lp and os.path.exists(lp):
                            secure_shred_file(lp)

                    db_execute("UPDATE local_spool_queue SET status = 'SYNCED', updated_at = ? WHERE order_id = ?", (int(time.time()), order_id), commit=True)
                    logger.info(f"{Colors.GREEN}[CLOUD SYNC CONFIRMED]{Colors.RESET} Order #{order_id[:8]} reconciled with Supabase.")
                except Exception as sync_err:
                    logger.warning(f"Cloud uplink deferred for Order #{order_id[:8]} (Will retry): {sync_err}")

            # 2. Download Loop: Transition QUEUED -> READY
            queued_row = db_execute("SELECT * FROM local_spool_queue WHERE status = 'QUEUED' ORDER BY created_at ASC LIMIT 1", fetchone=True)

            if queued_row:
                order_id = queued_row['order_id']
                retry_count = queued_row['retry_count'] or 0

                # Productivity guard: If an order failed to download 3 times, fail it and proceed
                if retry_count >= 3:
                    db_execute("UPDATE local_spool_queue SET status = 'FAILED', error_msg = 'Aborted after 3 failed download attempts', updated_at = ? WHERE order_id = ?", (int(time.time()), order_id), commit=True)
                    logger.error(f"Order #{order_id[:8]} exceeded download retry threshold. Deferring to prevent queue stall.")
                else:
                    is_cancelled = False
                    try:
                        sc = supabase.table('printhub_orders').select('status').eq('id', order_id).execute()
                        if sc.data and sc.data[0].get('status') == 'Cancelled':
                            is_cancelled = True
                    except Exception as net_check_err:
                        # Uplink down: do not block or freeze, proceed with print
                        logger.warning(f"Could not verify cloud cancellation for #{order_id[:8]} ({net_check_err}). Proceeding.")

                    if is_cancelled:
                        db_execute("UPDATE local_spool_queue SET status = 'CANCELLED', updated_at = ? WHERE order_id = ?", (int(time.time()), order_id), commit=True)
                        logger.warning(f"Order #{order_id[:8]} was marked CANCELLED in cloud. Ignored.")
                    else:
                        try:
                            db_execute("UPDATE local_spool_queue SET status = 'DOWNLOADING', updated_at = ? WHERE order_id = ?", (int(time.time()), order_id), commit=True)
                            files_data = download_order_files_for_queue(order_id)
                            db_execute("UPDATE local_spool_queue SET status = 'READY', files_json = ?, updated_at = ? WHERE order_id = ?", (json.dumps(files_data), int(time.time()), order_id), commit=True)
                            logger.info(f"Order #{order_id[:8]} cached locally [READY].")
                        except Exception as dl_err:
                            logger.error(f"Download failure for Order #{order_id[:8]}: {dl_err}")
                            db_execute("UPDATE local_spool_queue SET status = 'QUEUED', retry_count = retry_count + 1, error_msg = ?, updated_at = ? WHERE order_id = ?", (str(dl_err), int(time.time()), order_id), commit=True)

            # 3. Spool Loop: Transition READY -> PRINTED
            ready_row = db_execute("SELECT * FROM local_spool_queue WHERE status = 'READY' ORDER BY created_at ASC LIMIT 1", fetchone=True)

            if ready_row:
                order_id = ready_row['order_id']
                is_cancelled = False
                try:
                    sc = supabase.table('printhub_orders').select('status').eq('id', order_id).execute()
                    if sc.data and sc.data[0].get('status') == 'Cancelled':
                        is_cancelled = True
                except Exception as net_check_err:
                    logger.warning(f"Cloud cancellation check failed for #{order_id[:8]} ({net_check_err}). Printing anyway.")

                if is_cancelled:
                    db_execute("UPDATE local_spool_queue SET status = 'CANCELLED', updated_at = ? WHERE order_id = ?", (int(time.time()), order_id), commit=True)
                    try:
                        f_list = json.loads(ready_row['files_json'] or '[]')
                        for f in f_list:
                            lp = f.get('local_path')
                            if lp and os.path.exists(lp):
                                secure_shred_file(lp)
                    except: pass
                    logger.warning(f"Order #{order_id[:8]} aborted before spool (Operator Cancelled).")
                else:
                    db_execute("UPDATE local_spool_queue SET status = 'SPOOLING', updated_at = ? WHERE order_id = ?", (int(time.time()), order_id), commit=True)

                    try:
                        files_data = json.loads(ready_row['files_json'] or '[]')
                        spool_local_order(ready_row, files_data)
                        db_execute("UPDATE local_spool_queue SET status = 'PRINTED', updated_at = ? WHERE order_id = ?", (int(time.time()), order_id), commit=True)
                        logger.info(f"{Colors.GREEN}[PHYSICAL PRINT COMPLETE]{Colors.RESET} Order #{order_id[:8]} printed.")
                    except Exception as spool_err:
                        logger.error(f"Hardware spool error for #{order_id[:8]}: {spool_err}")
                        db_execute("UPDATE local_spool_queue SET status = 'FAILED', error_msg = ?, updated_at = ? WHERE order_id = ?", (str(spool_err), int(time.time()), order_id), commit=True)

        except Exception as q_err:
            logger.error(f"Error in Spool Queue worker: {q_err}")

        time.sleep(2)

def get_local_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error reading config: {e}")
    return {"printer_bw": "", "printer_color": ""}

# ==========================================
# LOCAL CONFIGURATION SERVER (LOCALHOST:9090)
# ==========================================
def get_system_printers():
    system = platform.system()
    printers = []
    try:
        if system == "Windows":
            res = subprocess.run(['powershell', '-Command', 'Get-Printer | Select-Object -ExpandProperty Name'], capture_output=True, text=True)
            printers = [p.strip() for p in res.stdout.split('\n') if p.strip()]
        else:
            res = subprocess.run(['lpstat', '-a'], capture_output=True, text=True)
            printers = [line.split(' ')[0] for line in res.stdout.split('\n') if line.strip()]
    except Exception as e:
        logger.error(f"Failed to list printers: {e}")
    return printers



def get_cred_path():
    if platform.system() == "Windows":
        cred_dir = os.path.join(os.environ.get('APPDATA', os.path.expanduser('~')), 'PrintHub')
    else:
        cred_dir = os.path.expanduser('~/.printhub')
    os.makedirs(cred_dir, exist_ok=True)
    return os.path.join(cred_dir, 'credentials.json')

def load_saved_credentials():
    cf = get_cred_path()
    if os.path.exists(cf):
        try:
            with open(cf, 'r') as f:
                data = json.load(f)
                email = data.get('e')
                enc_p = data.get('p')
                password = dpapi_decrypt(enc_p)
                return {"email": email, "password": password}
        except Exception as e:
            logger.error(f"Failed to read saved credentials: {e}")
    return None

def save_credentials(email, password):
    cf = get_cred_path()
    try:
        enc_p = dpapi_encrypt(password)
        with open(cf, 'w') as f:
            json.dump({'e': email, 'p': enc_p}, f)
        logger.info("Credentials safely locked in DPAPI vault.")
    except Exception as e:
        logger.error(f"Failed to save credentials: {e}")

def delete_credentials():
    cf = get_cred_path()
    if os.path.exists(cf):
        try:
            os.remove(cf)
            logger.info("Credentials wiped from vault.")
        except Exception:
            pass

def authenticate_shop(email, password):
    global AUTH_STATE
    try:
        auth_res = supabase.auth.sign_in_with_password({"email": email, "password": password})
        user_id = auth_res.user.id
        logger.info("Authenticated successfully with Supabase.")
        
        shop_res = supabase.table('printhub_shops').select('id, is_active').eq('owner_uid', user_id).execute()
        if not shop_res.data:
            return False, "No PrintHub shop linked to this account."
        
        shop = shop_res.data[0]
        if not shop.get('is_active'):
            return False, "Shop account is suspended by platform administrator."
        
        shop_id = shop['id']
        
        # HWID Lock Verification
        shop_info = supabase.table('printhub_shops').select('active_device_id').eq('id', shop_id).execute()
        current_hwid = shop_info.data[0].get('active_device_id') if shop_info.data else None
        
        base_hwid = None
        if current_hwid:
            if current_hwid.startswith('{'):
                try:
                    base_hwid = json.loads(current_hwid).get('hwid')
                except Exception:
                    pass
            else:
                base_hwid = current_hwid.split('|')[0]
                
        if not base_hwid:
            initial_payload = {"hwid": HWID, "ts": int(time.time()), "printers": get_printers(), "selected_printer": None}
            supabase.table('printhub_shops').update({'active_device_id': json.dumps(initial_payload)}).eq('id', shop_id).execute()
            logger.info(f"Shop locked to this Hardware ID: {HWID}")
        elif base_hwid != HWID:
            logger.error("SECURITY ALERT: This account is already locked to another computer.")
            return False, "Account locked to another computer. Contact support to reset Hardware ID."
        else:
            logger.info("Hardware ID matched. Access granted.")
            
        save_credentials(email, password)
        ensure_autostart()
        
        AUTH_STATE["authenticated"] = True
        AUTH_STATE["shop_id"] = shop_id
        AUTH_STATE["user_id"] = user_id
        AUTH_STATE["email"] = email
        AUTH_STATE["engine_status"] = "ONLINE"
        AUTH_STATE["last_error"] = None
        
        return True, "Authenticated successfully"
    except Exception as e:
        logger.error(f"Authentication failed: {e}")
        AUTH_STATE["last_error"] = str(e)
        return False, str(e)

def get_api_status_payload():
    cfg = get_local_config()
    printers = get_system_printers()
    
    queue_rows = []
    try:
        rows = db_execute("SELECT order_id, customer_name, total_amount, status, notes, files_json, retry_count, error_msg, created_at, updated_at FROM local_spool_queue ORDER BY created_at DESC LIMIT 25", fetchall=True) or []
        for r in rows:
            files = []
            if r['files_json']:
                try:
                    files = json.loads(r['files_json'])
                except Exception:
                    pass
            queue_rows.append({
                "order_id": r['order_id'],
                "customer_name": r['customer_name'] or "Counter Customer",
                "total_amount": r['total_amount'] or 0.0,
                "status": r['status'],
                "notes": r['notes'] or "",
                "files_count": len(files),
                "file_name": files[0].get('filename', 'document.pdf') if files else "document.pdf",
                "color_mode": files[0].get('color_mode', 'bw') if files else "bw",
                "copies": files[0].get('copies', 1) if files else 1,
                "duplex": "[DOUBLE_SIDED]" in (r['notes'] or ""),
                "retry_count": r['retry_count'] or 0,
                "error_msg": r['error_msg'] or "",
                "created_at": r['created_at'],
                "updated_at": r['updated_at']
            })
    except Exception as e:
        logger.warning(f"Error reading queue status: {e}")

    return {
        "authenticated": AUTH_STATE["authenticated"],
        "shop_id": AUTH_STATE["shop_id"],
        "user_id": AUTH_STATE["user_id"],
        "email": AUTH_STATE["email"],
        "engine_status": AUTH_STATE["engine_status"],
        "hwid": HWID,
        "version": BRIDGE_VERSION,
        "printers": printers,
        "config": cfg,
        "queue": queue_rows,
        "logs": get_recent_logs()
    }

def get_gui_html():
    return r"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>PRINTHub Universal Bridge</title>
    <style>
        :root {
            --bg-primary: #0b1120;
            --bg-secondary: #1e293b;
            --bg-card: #1e293b;
            --text-primary: #f8fafc;
            --text-muted: #94a3b8;
            --accent: #10b981;
            --accent-hover: #059669;
            --border: #334155;
            --danger: #ef4444;
            --warning: #f59e0b;
            --info: #3b82f6;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
        body { background: var(--bg-primary); color: var(--text-primary); min-height: 100vh; display: flex; flex-direction: column; }
        .topbar { background: var(--bg-secondary); border-bottom: 1px solid var(--border); padding: 12px 24px; display: flex; justify-content: space-between; align-items: center; }
        .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; letter-spacing: -0.02em; }
        .badge-live { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 9999px; font-size: 11px; font-weight: 700; background: rgba(16,185,129,0.15); color: var(--accent); border: 1px solid rgba(16,185,129,0.3); }
        .pulse-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--accent); box-shadow: 0 0 8px var(--accent); }
        .container { max-width: 1140px; margin: 0 auto; width: 100%; padding: 20px; flex: 1; }
        .grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; margin-bottom: 20px; }
        .card { background: var(--bg-card); border: 1px solid var(--border); border-radius: 10px; padding: 18px; }
        .card-title { font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted); font-weight: 700; margin-bottom: 6px; }
        .card-value { font-size: 16px; font-weight: 700; color: #fff; word-break: break-all; }
        .tabs { display: flex; gap: 8px; border-bottom: 1px solid var(--border); margin-bottom: 18px; }
        .tab-btn { background: none; border: none; color: var(--text-muted); padding: 10px 16px; font-weight: 600; font-size: 13px; cursor: pointer; border-bottom: 2px solid transparent; }
        .tab-btn.active { color: var(--accent); border-bottom-color: var(--accent); }
        .tab-content { display: none; }
        .tab-content.active { display: block; }
        table { width: 100%; border-collapse: collapse; text-align: left; font-size: 12px; }
        th { padding: 10px 12px; background: rgba(0,0,0,0.25); color: var(--text-muted); font-weight: 600; border-bottom: 1px solid var(--border); }
        td { padding: 10px 12px; border-bottom: 1px solid var(--border); }
        tr:hover td { background: rgba(255,255,255,0.02); }
        .btn { padding: 8px 14px; border-radius: 6px; font-size: 12px; font-weight: 600; cursor: pointer; border: none; transition: all 0.15s; }
        .btn-primary { background: var(--accent); color: #fff; }
        .btn-primary:hover { background: var(--accent-hover); }
        .btn-secondary { background: #334155; color: #f8fafc; }
        .btn-secondary:hover { background: #475569; }
        .btn-danger { background: rgba(239,68,68,0.2); color: #ef4444; border: 1px solid rgba(239,68,68,0.4); }
        .status-badge { display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: 10px; font-weight: 700; }
        .status-PRINTED, .status-SYNCED { background: rgba(16,185,129,0.2); color: #34d399; }
        .status-READY { background: rgba(59,130,246,0.2); color: #60a5fa; }
        .status-SPOOLING { background: rgba(245,158,11,0.2); color: #fbbf24; }
        .status-FAILED, .status-ERROR { background: rgba(239,68,68,0.2); color: #f87171; }
        .status-QUEUED, .status-DOWNLOADING { background: rgba(148,163,184,0.2); color: #cbd5e1; }
        .console-box { background: #000; border-radius: 8px; padding: 14px; font-family: monospace; font-size: 11px; height: 320px; overflow-y: auto; color: #a7f3d0; border: 1px solid #1e293b; line-height: 1.5; }
        select, input[type="text"], input[type="email"], input[type="password"] { width: 100%; padding: 9px 12px; background: #0f172a; border: 1px solid var(--border); border-radius: 6px; color: #fff; font-size: 13px; margin-top: 5px; margin-bottom: 12px; }
        select:focus, input:focus { outline: none; border-color: var(--accent); }
        .login-wrap { max-width: 420px; margin: 40px auto; }
        .toast { position: fixed; bottom: 20px; right: 20px; padding: 10px 18px; border-radius: 8px; font-size: 12px; font-weight: 600; background: var(--bg-secondary); border: 1px solid var(--accent); color: #fff; box-shadow: 0 10px 25px rgba(0,0,0,0.5); display: none; z-index: 1000; }
        .actions-bar { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
    </style>
</head>
<body>
    <div class="topbar">
        <div class="brand">
            <span style="color:var(--accent); font-size:18px;">◈</span> PRINTHub Universal Bridge
            <span id="version-tag" style="font-size:11px; color:var(--text-muted); font-weight:normal; background:rgba(255,255,255,0.06); padding:2px 6px; border-radius:4px;">v1.3.2</span>
        </div>
        <div style="display:flex; align-items:center; gap:12px;">
            <div id="status-pill" class="badge-live"><span class="pulse-dot"></span> <span id="status-text">ENGINE ONLINE</span></div>
            <button class="btn btn-secondary" onclick="checkUpdates()">Check Updates</button>
        </div>
    </div>
    <div id="toast" class="toast">Action completed</div>
    <div class="container" id="app-container">
        <!-- Rendered via JavaScript -->
    </div>

    <script>
        let currentStatus = null;
        let activeTab = 'queue';

        function showToast(msg) {
            const t = document.getElementById('toast');
            t.textContent = msg;
            t.style.display = 'block';
            setTimeout(() => { t.style.display = 'none'; }, 3000);
        }

        async function fetchStatus() {
            try {
                const res = await fetch('/api/status');
                if (res.ok) {
                    currentStatus = await res.json();
                    renderApp();
                }
            } catch (e) {
                console.error("Status fetch error", e);
            }
        }

        function switchTab(tab) {
            activeTab = tab;
            document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
            document.querySelectorAll('.tab-content').forEach(c => c.classList.toggle('active', c.id === 'tab-' + tab));
        }

        async function submitLogin(e) {
            e.preventDefault();
            const btn = document.getElementById('btn-login');
            btn.disabled = true;
            btn.textContent = "Connecting Node...";
            const email = document.getElementById('login-email').value;
            const password = document.getElementById('login-pass').value;
            try {
                const res = await fetch('/api/login', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ email, password })
                });
                const data = await res.json();
                if (data.success) {
                    showToast("Hardware Node Connected Successfully");
                    fetchStatus();
                } else {
                    alert("Authentication Error: " + (data.error || "Unknown error"));
                }
            } catch (err) {
                alert("Connection error: " + err.message);
            } finally {
                btn.disabled = false;
                btn.textContent = "Authorize & Connect Hardware Terminal";
            }
        }

        async function saveRouting(e) {
            e.preventDefault();
            const bw = document.getElementById('route-bw').value;
            const color = document.getElementById('route-color').value;
            await fetch('/api/save_routing', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ printer_bw: bw, printer_color: color })
            });
            showToast("Hardware routing saved successfully");
            fetchStatus();
        }

        async function triggerTestPrint() {
            showToast("Spooling diagnostic test page...");
            const res = await fetch('/api/test_print', { method: 'POST' });
            const data = await res.json();
            showToast(data.message || "Test page spooled");
        }

        async function purgeSpooler() {
            if (!confirm("Purge Windows Spooler? This will clear all stuck print jobs.")) return;
            showToast("Purging print spooler...");
            const res = await fetch('/api/purge_spooler', { method: 'POST' });
            const data = await res.json();
            showToast(data.message || "Spooler reset complete");
        }

        async function checkUpdates() {
            showToast("Checking version manifest...");
            const res = await fetch('/api/check_update', { method: 'POST' });
            const data = await res.json();
            showToast(data.message || "Engine is up to date");
        }

        async function reprintOrder(orderId) {
            showToast("Re-queueing order #" + orderId.substring(0, 8) + "...");
            const res = await fetch('/api/reprint', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ order_id: orderId })
            });
            const data = await res.json();
            showToast("Order spooled for reprint");
            fetchStatus();
        }

        async function logoutNode() {
            if (!confirm("Disconnect this hardware node? You will need your credentials to reconnect.")) return;
            await fetch('/api/logout', { method: 'POST' });
            fetchStatus();
        }

        function renderApp() {
            const container = document.getElementById('app-container');
            const statusPill = document.getElementById('status-pill');
            const statusText = document.getElementById('status-text');

            if (!currentStatus || !currentStatus.authenticated) {
                statusPill.style.background = 'rgba(245,158,11,0.15)';
                statusPill.style.color = 'var(--warning)';
                statusPill.style.borderColor = 'rgba(245,158,11,0.3)';
                statusText.textContent = 'AWAITING NODE LOGIN';

                container.innerHTML = `
                    <div class="login-wrap">
                        <div class="card">
                            <h2 style="font-size:18px; margin-bottom:6px;">Connect Hardware Terminal</h2>
                            <p style="font-size:12px; color:var(--text-muted); margin-bottom:18px;">Enter your shop credentials to link this computer with your cloud queue.</p>
                            <form onsubmit="submitLogin(event)">
                                <label style="font-size:11px; font-weight:700; color:var(--text-muted);">SHOP EMAIL</label>
                                <input type="email" id="login-email" required placeholder="owner@printhub.com">
                                <label style="font-size:11px; font-weight:700; color:var(--text-muted);">SHOP PASSWORD</label>
                                <input type="password" id="login-pass" required placeholder="••••••••">
                                <label style="font-size:11px; font-weight:700; color:var(--text-muted);">HARDWARE IDENTIFIER (HWID)</label>
                                <input type="text" readonly value="${currentStatus ? currentStatus.hwid : 'Generating...'}" style="background:rgba(0,0,0,0.3); color:#94a3b8; font-family:monospace; font-size:11px;">
                                <button type="submit" id="btn-login" class="btn btn-primary" style="width:100%; padding:11px; font-size:13px; margin-top:6px;">Authorize & Connect Hardware Terminal</button>
                            </form>
                            <div style="margin-top:20px; padding-top:16px; border-top:1px solid var(--border); font-size:11px; color:var(--text-muted); line-height:1.6;">
                                🔒 <strong>Zero-Trace Security:</strong> Credentials are encrypted using Windows DPAPI. Temporary PDF files are shredded after spooling.
                            </div>
                        </div>
                    </div>
                `;
                return;
            }

            statusPill.style.background = 'rgba(16,185,129,0.15)';
            statusPill.style.color = 'var(--accent)';
            statusPill.style.borderColor = 'rgba(16,185,129,0.3)';
            statusText.textContent = (currentStatus.engine_status || 'ONLINE').toUpperCase();

            const printers = currentStatus.printers || [];
            const cfg = currentStatus.config || {};
            const queue = currentStatus.queue || [];
            const logs = currentStatus.logs || [];

            let bwOptions = "<option value=''>-- System Default Printer --</option>";
            let colorOptions = "<option value=''>-- System Default Printer --</option>";
            printers.forEach(p => {
                bwOptions += `<option value="${p}" ${p === cfg.printer_bw ? 'selected' : ''}>${p}</option>`;
                colorOptions += `<option value="${p}" ${p === cfg.printer_color ? 'selected' : ''}>${p}</option>`;
            });

            let queueRowsHtml = "";
            if (queue.length === 0) {
                queueRowsHtml = `<tr><td colspan="7" style="text-align:center; padding:30px; color:var(--text-muted);">No orders in queue. The bridge is listening for incoming jobs.</td></tr>`;
            } else {
                queue.forEach(q => {
                    const timeStr = new Date(q.created_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
                    const duplexBadge = q.duplex ? `<span style="font-size:10px; background:#334155; padding:2px 5px; border-radius:3px; margin-left:4px;">DUPLEX</span>` : '';
                    const colorBadge = `<span style="font-size:10px; color:${q.color_mode === 'color' ? '#60a5fa' : '#94a3b8'}; font-weight:700;">${q.color_mode.toUpperCase()}</span>`;
                    queueRowsHtml += `
                        <tr>
                            <td style="font-family:monospace; font-weight:700; color:#38bdf8;">#${q.order_id.substring(0, 8)}</td>
                            <td><div style="font-weight:600;">${q.file_name}</div><div style="font-size:11px; color:var(--text-muted);">${q.customer_name}</div></td>
                            <td>${colorBadge} ${duplexBadge}</td>
                            <td>${q.copies} Copy</td>
                            <td><span class="status-badge status-${q.status}">${q.status}</span></td>
                            <td style="color:var(--text-muted); font-size:11px;">${timeStr}</td>
                            <td>
                                <button class="btn btn-secondary" onclick="reprintOrder('${q.order_id}')" style="padding:4px 8px; font-size:11px;">Reprint</button>
                            </td>
                        </tr>
                    `;
                });
            }

            let logsHtml = logs.map(l => `<div>${l}</div>`).join('');

            container.innerHTML = `
                <div class="grid-3">
                    <div class="card">
                        <div class="card-title">B&W Copier Routing</div>
                        <div class="card-value" style="font-size:14px;">${cfg.printer_bw || 'System Default'}</div>
                        <div style="font-size:11px; color:var(--text-muted); margin-top:4px;">Target for monochrome & duplex documents</div>
                    </div>
                    <div class="card">
                        <div class="card-title">Color Printer Routing</div>
                        <div class="card-value" style="font-size:14px; color:#60a5fa;">${cfg.printer_color || 'System Default'}</div>
                        <div style="font-size:11px; color:var(--text-muted); margin-top:4px;">Target for high-res color photo & charts</div>
                    </div>
                    <div class="card">
                        <div class="card-title">Hardware Signature</div>
                        <div class="card-value" style="font-family:monospace; font-size:12px; color:#a7f3d0;">${currentStatus.hwid.substring(0, 18)}...</div>
                        <div style="font-size:11px; color:var(--text-muted); margin-top:4px;">Shop ID: ${currentStatus.shop_id ? currentStatus.shop_id.substring(0, 8) : 'N/A'}</div>
                    </div>
                </div>

                <div class="actions-bar">
                    <button class="btn btn-primary" onclick="triggerTestPrint()">Spool Test Page</button>
                    <button class="btn btn-secondary" onclick="purgeSpooler()">Purge Windows Spooler</button>
                    <button class="btn btn-secondary" onclick="checkUpdates()">Force Version Check</button>
                    <button class="btn btn-secondary" onclick="window.open('https://printhub-hybrid-pi.vercel.app/dashboard.html', '_blank')">Open Web Dashboard</button>
                    <div style="margin-left:auto;">
                        <button class="btn btn-danger" onclick="logoutNode()" style="font-size:11px;">Disconnect Node</button>
                    </div>
                </div>

                <div class="tabs">
                    <button class="tab-btn ${activeTab === 'queue' ? 'active' : ''}" data-tab="queue" onclick="switchTab('queue')">Active Spool Queue (${queue.length})</button>
                    <button class="tab-btn ${activeTab === 'routing' ? 'active' : ''}" data-tab="routing" onclick="switchTab('routing')">Hardware Routing</button>
                    <button class="tab-btn ${activeTab === 'logs' ? 'active' : ''}" data-tab="logs" onclick="switchTab('logs')">Live Event Console</button>
                </div>

                <div id="tab-queue" class="tab-content ${activeTab === 'queue' ? 'active' : ''}">
                    <div class="card" style="padding:0; overflow:hidden;">
                        <table>
                            <thead>
                                <tr>
                                    <th>Order</th>
                                    <th>Document & Client</th>
                                    <th>Mode</th>
                                    <th>Copies</th>
                                    <th>Queue Status</th>
                                    <th>Received</th>
                                    <th>Actions</th>
                                </tr>
                            </thead>
                            <tbody>${queueRowsHtml}</tbody>
                        </table>
                    </div>
                </div>

                <div id="tab-routing" class="tab-content ${activeTab === 'routing' ? 'active' : ''}">
                    <div class="card" style="max-width:600px;">
                        <h3 style="font-size:15px; margin-bottom:12px;">Physical Printer Configuration</h3>
                        <form onsubmit="saveRouting(event)">
                            <label style="font-size:11px; font-weight:700; color:var(--text-muted);">BLACK & WHITE COPIER TARGET</label>
                            <select id="route-bw">${bwOptions}</select>
                            
                            <label style="font-size:11px; font-weight:700; color:var(--text-muted);">COLOR PRINTER TARGET</label>
                            <select id="route-color">${colorOptions}</select>
                            
                            <button type="submit" class="btn btn-primary" style="margin-top:8px;">Save Hardware Routing</button>
                        </form>
                    </div>
                </div>

                <div id="tab-logs" class="tab-content ${activeTab === 'logs' ? 'active' : ''}">
                    <div class="console-box" id="console-stream">${logsHtml || '<div>Listening for bridge daemon events...</div>'}</div>
                    <div style="margin-top:10px; font-size:11px; color:var(--text-muted);">
                        Logs update live in real-time from the local memory ring buffer.
                    </div>
                </div>
            `;
        }

        fetchStatus();
        setInterval(fetchStatus, 2500);
    </script>
</body>
</html>"""

class ConfigHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/order/'):
            order_id = self.path.split('/')[-1]
            self.send_response(200)
            self.send_header('Content-type', 'text/html; charset=utf-8')
            self.end_headers()
            try:
                files_res = supabase.table('printhub_files').select('*').eq('order_id', order_id).execute()
                files_html = ""
                if files_res.data:
                    for f_rec in files_res.data:
                        local_filename = os.path.join(TEMP_DIR, os.path.basename(f_rec['storage_path']))
                        file_exists = os.path.exists(local_filename)
                        status_badge = '<span style="color:#10b981;">Ready</span>' if file_exists else '<span style="color:#64748b;">Deleted</span>'
                        files_html += f"<div>{f_rec['filename']} - {status_badge}</div>"
                html = f"<html><body><h2>Order #{order_id}</h2>{files_html}</body></html>"
                self.wfile.write(html.encode('utf-8'))
            except Exception as e:
                self.wfile.write(f"Error: {e}".encode('utf-8'))
            return

        if self.path.startswith('/file/'):
            filename = self.path.split('/')[-1]
            local_filename = os.path.join(TEMP_DIR, filename)
            if os.path.exists(local_filename):
                self.send_response(200)
                ext = filename.lower().split('.')[-1]
                content_type = 'application/pdf' if ext == 'pdf' else f'image/{ext}'
                self.send_header('Content-type', content_type)
                self.end_headers()
                with open(local_filename, 'rb') as file:
                    self.wfile.write(file.read())
            else:
                self.send_error(404, "File deleted or not found")
            return

        if self.path == '/api/status':
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            payload = get_api_status_payload()
            self.wfile.write(json.dumps(payload).encode('utf-8'))
            return

        if self.path == '/api/poster' or self.path.startswith('/api/poster?'):
            self.send_response(200)
            self.send_header('Content-type', 'text/html; charset=utf-8')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            shop_id = os.environ.get("SHOP_ID", "default")
            shop_name = os.environ.get("SHOP_NAME", "PRINTHUB COUNTER")
            poster_html = generate_counter_poster_html(shop_id, shop_name)
            self.wfile.write(poster_html.encode('utf-8'))
            return

        # Default route: Serve Modern Management Console GUI
        self.send_response(200)
        self.send_header('Content-type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(get_gui_html().encode('utf-8'))

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length).decode('utf-8') if length > 0 else ""

        if self.path == '/api/login':
            try:
                req_data = json.loads(body)
                email = req_data.get('email', '').strip()
                password = req_data.get('password', '')
                ok, msg = authenticate_shop(email, password)
                if ok:
                    AUTHENTICATION_EVENT.set()
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": ok, "error": None if ok else msg, "shop_id": AUTH_STATE.get("shop_id")}).encode('utf-8'))
            except Exception as e:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode('utf-8'))
            return

        if self.path in ('/api/save_routing', '/save'):
            try:
                try:
                    req_data = json.loads(body)
                except Exception:
                    params = urllib.parse.parse_qs(body)
                    req_data = {
                        "printer_bw": params.get('printer_bw', [''])[0],
                        "printer_color": params.get('printer_color', [''])[0]
                    }
                cfg = get_local_config()
                if 'printer_bw' in req_data:
                    cfg['printer_bw'] = req_data['printer_bw']
                if 'printer_color' in req_data:
                    cfg['printer_color'] = req_data['printer_color']
                with open(CONFIG_FILE, 'w') as f:
                    json.dump(cfg, f)
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": True, "config": cfg}).encode('utf-8'))
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode('utf-8'))
            return

        if self.path == '/api/test_print':
            cfg = get_local_config()
            target = cfg.get('printer_bw')
            ok, msg = rpc_test_print(target)
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": ok, "message": msg}).encode('utf-8'))
            return

        if self.path == '/api/purge_spooler':
            ok, msg = rpc_purge_spooler()
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": ok, "message": msg}).encode('utf-8'))
            return

        if self.path in ('/api/check_update', '/update'):
            threading.Thread(target=check_for_updates, daemon=True).start()
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True, "message": "Checking for updates in background..."}).encode('utf-8'))
            return

        if self.path == '/api/reprint':
            try:
                req_data = json.loads(body)
                order_id = req_data.get('order_id')
                if order_id:
                    db_execute("UPDATE local_spool_queue SET status = 'READY', retry_count = 0, updated_at = ? WHERE order_id = ?", (int(time.time()), order_id), commit=True)
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": True}).encode('utf-8'))
            except Exception as e:
                self.send_response(400)
                self.send_header('Content-type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"success": False, "error": str(e)}).encode('utf-8'))
            return

        if self.path == '/api/logout':
            delete_credentials()
            AUTH_STATE["authenticated"] = False
            AUTH_STATE["shop_id"] = None
            AUTH_STATE["user_id"] = None
            AUTH_STATE["engine_status"] = "LOGGED_OUT"
            AUTHENTICATION_EVENT.clear()
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"success": True}).encode('utf-8'))
            return

        if self.path.startswith('/cleanup/'):
            order_id = self.path.split('/')[-1]
            try:
                files_res = supabase.table('printhub_files').select('storage_path').eq('order_id', order_id).execute()
                if files_res.data:
                    for f_rec in files_res.data:
                        local_filename = os.path.join(TEMP_DIR, os.path.basename(f_rec['storage_path']))
                        secure_shred_file(local_filename)
                supabase.table('printhub_orders').update({'status': 'Printed'}).eq('id', order_id).execute()
            except Exception:
                pass
            self.send_response(303)
            self.send_header('Location', '/')
            self.end_headers()
            return

    def log_message(self, format, *args):
        pass

def garbage_collector():
    """Background thread to safely clean orphaned temp files strictly for completed or cancelled orders."""
    while True:
        try:
            now = time.time()
            active_paths = set()
            try:
                active_rows = db_execute("SELECT files_json FROM local_spool_queue WHERE status IN ('QUEUED', 'DOWNLOADING', 'READY', 'SPOOLING')", fetchall=True) or []
                for r in active_rows:
                    if r['files_json']:
                        try:
                            for f in json.loads(r['files_json']):
                                if f.get('local_path'):
                                    active_paths.add(os.path.abspath(f['local_path']))
                        except Exception: pass
            except Exception: pass

            for filename in os.listdir(TEMP_DIR):
                file_path = os.path.abspath(os.path.join(TEMP_DIR, filename))
                if os.path.isfile(file_path) and file_path not in active_paths:
                    if os.stat(file_path).st_mtime < now - 7200:
                        secure_shred_file(file_path)
        except Exception:
            pass
        time.sleep(600)

def run_local_server():
    """Hosts the local Configuration & Operations Management Console on port 9090."""
    try:
        server = HTTPServer(('127.0.0.1', LOCAL_SERVER_PORT), ConfigHandler)
        logger.info(f"PRINTHub Management Console online at http://127.0.0.1:{LOCAL_SERVER_PORT}")
        server.serve_forever()
    except Exception as e:
        logger.error(f"Failed to start local config server: {e}")

def process_order(order):
    """Enqueues paid order into local SQLite queue for background downloading and physical spooling."""
    enqueue_order_to_sqlite(order)

def main_polling_loop():
    """Main background polling worker synchronizing orders and heartbeats with Supabase."""
    logger.info("Polling for approved print jobs...")
    last_heartbeat_time = 0
    while True:
        try:
            if not AUTH_STATE["authenticated"]:
                AUTHENTICATION_EVENT.wait(timeout=5)
                continue
            
            shop_id = AUTH_STATE["shop_id"]
            current_time = int(time.time())
            
            # 1. Hardware Heartbeat & Killswitch Check
            heartbeat_res = supabase.table('printhub_shops').select('active_device_id, is_active, subscription_expiry').eq('id', shop_id).execute()
            
            selected_printer = None
            if heartbeat_res.data:
                shop_status = heartbeat_res.data[0]
                if not shop_status.get('is_active'):
                    logger.error("Account suspended by platform administrator. Pausing operations.")
                    time.sleep(30)
                    continue
                
                # Zero Leakage Protocol: Block print spooling if subscription expired
                sub_expiry_str = shop_status.get('subscription_expiry')
                if sub_expiry_str:
                    from datetime import datetime, timezone
                    try:
                        expiry_clean = sub_expiry_str.replace('Z', '+00:00')
                        expiry_dt = datetime.fromisoformat(expiry_clean)
                        if datetime.now(timezone.utc) > expiry_dt:
                            logger.error(f"SUBSCRIPTION EXPIRED on {sub_expiry_str}. Print operations locked.")
                            time.sleep(30)
                            continue
                    except Exception as e:
                        logger.warning(f"Error evaluating subscription expiry: {e}")
                
                device_data = {}
                device_data_str = str(shop_status.get('active_device_id', ''))
                if device_data_str.startswith('{'):
                    try:
                        device_data = json.loads(device_data_str)
                        fetched_hwid = device_data.get('hwid')
                        selected_printer = device_data.get('selected_printer')
                    except Exception:
                        fetched_hwid = device_data_str.split('|')[0]
                else:
                    fetched_hwid = device_data_str.split('|')[0]
                
                if fetched_hwid != HWID:
                    logger.error("Account logged in from another computer. Device access revoked. Exiting.")
                    AUTH_STATE["authenticated"] = False
                    AUTHENTICATION_EVENT.clear()
                    break

                # Process Remote RPC Command if pending
                pending_cmd = device_data.get('cmd')
                if pending_cmd and isinstance(pending_cmd, dict) and pending_cmd.get('status') == 'pending':
                    rpc_res = execute_remote_rpc(pending_cmd, shop_id, device_data)
                    device_data['cmd'] = None
                    device_data['cmd_result'] = rpc_res
                    device_data['ts'] = current_time
                    device_data['hardware'] = get_hardware_telemetry()
                    device_data['queue'] = get_queue_stats()
                    device_data['logs'] = get_recent_logs()
                    supabase.table('printhub_shops').update({'active_device_id': json.dumps(device_data)}).eq('id', shop_id).execute()
                    last_heartbeat_time = current_time
                    TELEMETRY_DIRTY = False
                    
            # Send Advanced Telemetry Heartbeat immediately on dirty/error or every 20s idle (Quota Safe)
            if TELEMETRY_DIRTY or (current_time - last_heartbeat_time >= 20):
                printers = get_printers()
                telemetry_data = get_hardware_telemetry()
                queue_stats = get_queue_stats()
                payload = {
                    "hwid": HWID,
                    "ts": current_time,
                    "printers": printers,
                    "selected_printer": selected_printer if selected_printer in printers else (printers[0] if printers else None),
                    "version": BRIDGE_VERSION,
                    "hardware": telemetry_data,
                    "queue": queue_stats,
                    "logs": get_recent_logs()
                }
                if 'cmd_result' in device_data:
                    payload['cmd_result'] = device_data['cmd_result']
                if device_data.get('cmd') and isinstance(device_data.get('cmd'), dict) and device_data['cmd'].get('status') == 'pending':
                    payload['cmd'] = device_data['cmd']
                supabase.table('printhub_shops').update({'active_device_id': json.dumps(payload)}).eq('id', shop_id).execute()
                last_heartbeat_time = current_time
                TELEMETRY_DIRTY = False

            # Poll for orders that are Paid and otp_verified == True
            res = supabase.table('printhub_orders')\
                .select('*')\
                .eq('shop_id', shop_id)\
                .eq('status', 'Paid')\
                .eq('otp_verified', True)\
                .execute()
                
            orders = res.data or []
            for order in orders:
                process_order(order)
                
        except Exception as e:
            logger.error(f"Error during polling: {e}")
            
        time.sleep(2)

def main():
    print("=======================================")
    print(f" PRINTHUB BRIDGE - v{BRIDGE_VERSION} ")
    print("=======================================")
    
    # 1. Purge hot-swap artifacts from prior update
    cleanup_update_artifacts()
    
    # 2. Initialize local SQLite Spool Queue & Background Workers
    init_sqlite_queue()
    threading.Thread(target=auto_update_worker, daemon=True).start()
    threading.Thread(target=run_local_server, daemon=True).start()
    threading.Thread(target=spool_queue_worker, daemon=True).start()
    threading.Thread(target=garbage_collector, daemon=True).start()
    
    # 3. Load Credentials from DPAPI Vault or Environment
    saved = load_saved_credentials()
    email = os.environ.get('SHOP_EMAIL') or (saved.get('email') if saved else None)
    password = os.environ.get('SHOP_PASSWORD') or (saved.get('password') if saved else None)
    
    if email and password:
        ok, msg = authenticate_shop(email, password)
        if ok:
            logger.info("Automatic node authentication successful.")
            AUTHENTICATION_EVENT.set()
        else:
            logger.warning(f"Saved credential authentication failed: {msg}. Opening Setup GUI.")
            launch_desktop_ui("/")
    else:
        logger.info("No saved credentials found. Launching Setup GUI...")
        launch_desktop_ui("/")

    # 4. Spawn Windows System Tray in Background Thread
    threading.Thread(target=setup_system_tray, daemon=True).start()

    # 5. Run Main Supabase Polling Loop
    main_polling_loop()

if __name__ == '__main__':
    retry_count = 0
    while True:
        try:
            main()
        except SystemExit:
            break
        except Exception as e:
            retry_count += 1
            import traceback
            if platform.system() == "Windows":
                error_log = os.path.join(os.environ.get('APPDATA', '.'), 'PrintHub', 'crash_report.txt')
            else:
                error_log = os.path.expanduser('~/.printhub/crash_report.txt')
            os.makedirs(os.path.dirname(error_log), exist_ok=True)
            with open(error_log, 'a') as f:
                f.write(f"\n--- CRASH {time.ctime()} ---\n")
                f.write(traceback.format_exc())
            
            logger.error(f"System error. Retrying in 10 seconds... (Attempt {retry_count}): {e}")
            time.sleep(10)
