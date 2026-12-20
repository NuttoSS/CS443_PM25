import importlib.util
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RAW_CSV = ROOT / "data" / "raw" / "real" / "air4thai_pm25_aqi.csv"
WAREHOUSE_DIR = ROOT / "data" / "warehouse"
RUNS_DIR = WAREHOUSE_DIR / "runs"
PROFILE_DIR = ROOT / "data" / "processed" / "metadata"
STREAMLIT_PORTS = range(8501, 8511)


def load_environment():
    environment = os.environ.copy()
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                key = key.strip()
                if key and value.strip() and not environment.get(key):
                    environment[key] = value.strip()
    return environment


def port_is_available(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def select_dashboard_target():
    port = next(
        (candidate for candidate in STREAMLIT_PORTS if port_is_available(candidate)),
        None,
    )
    if port is None:
        raise RuntimeError(
            f"ไม่พบพอร์ตว่างในช่วง {STREAMLIT_PORTS.start}-{STREAMLIT_PORTS.stop - 1}"
        )

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    database_path = RUNS_DIR / f"pm25_run_{timestamp}_{os.getpid()}.db"
    return port, database_path


def validate_setup(environment):
    missing_modules = [
        module
        for module in ("pandas", "plotly", "streamlit")
        if importlib.util.find_spec(module) is None
    ]
    if missing_modules:
        raise RuntimeError(
            "ขาดแพ็กเกจ "
            + ", ".join(missing_modules)
            + "; ติดตั้งครั้งเดียวด้วย `python -m pip install -r requirements.txt`"
        )
    if not environment.get("OPENAQ_API_KEY", "").strip():
        raise RuntimeError(
            "ไม่พบ OPENAQ_API_KEY; ใส่ค่าในไฟล์ .env ตาม .env.example ก่อนรัน"
        )
    if not RAW_CSV.is_file():
        raise FileNotFoundError(f"ไม่พบ Raw CSV ที่ ETL ต้องใช้: {RAW_CSV}")


def wait_for_streamlit(process, url, timeout_seconds=60):
    deadline = time.monotonic() + timeout_seconds
    health_url = url.rstrip("/") + "/_stcore/health"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"Streamlit หยุดทำงานก่อนเปิดหน้าเว็บ (exit code {process.returncode})"
            )
        try:
            with urllib.request.urlopen(health_url, timeout=2) as response:
                if response.status == 200 and response.read(32).strip() == b"ok":
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.5)
    raise TimeoutError(
        f"รอ Streamlit เกิน {timeout_seconds} วินาที; ตรวจข้อความ error ใน VS Code Terminal"
    )


def main():
    os.chdir(ROOT)
    environment = load_environment()
    validate_setup(environment)

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    environment["CS443_PROFILE_OUTPUT"] = str(PROFILE_DIR)

    port, database_path = select_dashboard_target()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    environment["PM25_DB_PATH"] = str(database_path)

    build_command = [
        sys.executable,
        str(ROOT / "src" / "build_real.py"),
        "--start",
        "2025-01-01",
        "--end",
        "2025-12-31",
        "--max-locations",
        "20",
    ]
    export_command = [sys.executable, str(ROOT / "src" / "export_warehouse.py")]

    print("กำลังดึงและประมวลผลข้อมูล PM2.5 ...")
    subprocess.run(build_command, cwd=ROOT, env=environment, check=True)
    subprocess.run(export_command, cwd=ROOT, env=environment, check=True)

    dashboard_url = f"http://127.0.0.1:{port}"
    streamlit_command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(ROOT / "app" / "app.py"),
        f"--server.port={port}",
        "--server.headless=true",
    ]
    process = subprocess.Popen(streamlit_command, cwd=ROOT, env=environment)
    wait_for_streamlit(process, dashboard_url)

    print(f"Dashboard พร้อมใช้งาน: {dashboard_url}")
    print(f"ฐานข้อมูลรอบนี้: {database_path}")
    if not webbrowser.open_new_tab(dashboard_url):
        print("เปิด browser อัตโนมัติไม่สำเร็จ; เปิด URL ด้านบนด้วยตนเอง")


if __name__ == "__main__":
    main()
