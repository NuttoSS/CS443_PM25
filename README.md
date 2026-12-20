# Smart City PM2.5 Data Warehouse

โครงงาน Data Warehouse สำหรับวิเคราะห์ PM2.5 จากข้อมูลจริงหลายแหล่ง ใช้
SQLite เป็น relational warehouse, Python สำหรับ ETL และ Streamlit สำหรับ Dashboard

## โครงสร้างและการทำงาน

- `sql/01_create_schema.sql`: Star Schema, Staging, DQ Log และ Quarantine
- `sql/04_data_mart.sql`: Data Mart View และ Aggregate Table
- `sql/05_olap_queries.sql`: OLAP queries 11 รายการ
- `src/build_real.py`: ดึง/โหลด API และ CSV สร้างคลังข้อมูลจริง
- `src/export_warehouse.py`: ส่งออก Fact, Dimension, Staging และผล OLAP เป็น CSV
- `src/scd.py`: SCD Type 2 สำหรับสถานี
- `app/app.py`: Streamlit Dashboard
- `run_project.py`: รัน ETL/ส่งออกข้อมูล แล้วเปิด Streamlit ใน browser อัตโนมัติ
- `data/warehouse/pm25_real.db`: SQLite warehouse
- `data/raw/real/`: Raw source files; ห้ามใส่ `.env` หรือ API keys ในชุดส่งงาน

## ติดตั้งและรัน

ใช้ Python 3.10 ขึ้นไป:

```powershell
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

กรอก API keys ลงใน `.env` เฉพาะเครื่อง ห้าม commit หรือเผยแพร่ไฟล์นี้ จากนั้น:

```powershell
python run_project.py
```

หรือเปิด `run_project.py` ใน VS Code แล้วกด **Run Python File**. สคริปต์จะรัน
ETL และส่งออก CSV ก่อน จากนั้นเปิด Dashboard ใน browser โดยอัตโนมัติ
แต่ละรอบใช้ไฟล์ฐานข้อมูลแยกใน `data/warehouse/runs/` และเลือกพอร์ตว่าง
จึงไม่ลบหรือเขียนทับฐานข้อมูลที่ Dashboard เดิมอาจกำลังใช้อยู่
การกด Run Python File ใช้ VS Code Integrated Terminal; ไม่ต้องเปิด terminal แยกเอง.

ผล Profiling/Reconciliation จากการรัน ETL ถูกเก็บใน
`data/processed/metadata/`. การทำงานนี้ไม่สร้างเอกสารรายงานหรือ Static Dashboard Preview.

ETL ต้องมีไฟล์ `data/raw/real/air4thai_pm25_aqi.csv` อยู่ก่อนเริ่มทำงาน
(ไฟล์ที่ดาวน์โหลดมาเป็นข้อมูล Air4Thai ของจังหวัดสุพรรณบุรี) โดยจะบันทึกลง
`stg_airthai_csv` เพื่อทำ profiling. ชุด CSV นี้ไม่ถูกนำไปรวมกับ Fact เนื่องจาก
พื้นที่ไม่ทับซ้อนกับสถานี OpenAQ ใน Fact ปัจจุบัน จึงไม่ควรอ้างว่าเป็นการกระทบยอด
ข้ามแหล่งข้อมูล แหล่งข้อมูลอุตุนิยมวิทยา Open-Meteo ถูกเชื่อมกับ Fact ด้วยเวลา
ท้องถิ่นและพิกัดของสถานี

ไฟล์ `data/processed/metadata/source_inventory.csv` แสดงผล Source Profiling และ
`data/processed/metadata/source_catalog.csv` ระบุ URL วันที่ดาวน์โหลด/ดึงข้อมูล เงื่อนไขการใช้
และข้อจำกัดใบอนุญาต ตรวจเงื่อนไขต้นทางก่อนเผยแพร่ข้อมูลดิบ โดยเฉพาะ API
ที่ไม่ได้ระบุ license ชัดเจน
รายละเอียดไฟล์ต้นทางอยู่ใน `data/raw/real/README.md`.

Dashboard ให้ติ๊กเลือกจังหวัดได้หลายจังหวัดจาก Snapshot GISTDA ล่าสุด
(สูงสุด 77 จังหวัด) โดยเริ่มต้นไม่เลือกจังหวัดใด และแสดงเฉพาะจังหวัดที่เลือก
ข้อมูลประวัติ OpenAQ แสดงเฉพาะจังหวัดที่มีสถานีในข้อมูล; จังหวัดที่ไม่มีประวัติ
ยังดู Snapshot GISTDA ได้

