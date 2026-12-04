# grad-email-finder-prototype

#Code below should run Emory page finder:
cd grad-email-finder-prototype
python -m pip install requests beautifulsoup4
python scripts/find_emory_grad_student_pages.py 

python scripts/find_emory_grad_student_pages.py --max-pages 1000 --delay 1.0

python scripts/find_emory_grad_student_pages.py --max-pages 100 --delay 2

#Code should run for the School of Public Health specifically: 
cd /workspaces/grad-email-finder-prototype
pwd
git pull origin main
ls -l scripts/list_sph_phd_student_profiles.py
python scripts/list_sph_phd_student_profiles.py

#Code to copy individual web pages for Public Health:
cd /workspaces/grad-email-finder-prototype

python - <<'PY'
import csv
import json
from pathlib import Path
from urllib.parse import urlsplit

csv_path = Path("/workspaces/grad-email-finder-prototype/sph-phd-student-profiles.csv")
script_path = Path(".github/workflows/scripts/scrape_emory_directories.py")

source = script_path.read_text(encoding="utf-8")
start = source.find("DIRECTORIES = {")
marker = "\n}\nFIELDS ="
end = source.find(marker, start)

if start == -1 or end == -1:
    raise SystemExit("Could not locate the DIRECTORIES dictionary in the script.")

block = source[start:end]

with csv_path.open(newline="", encoding="utf-8") as file:
    urls = sorted({
        (row.get("url") or "").strip()
        for row in csv.DictReader(file)
        if row.get("url")
    })

entries = []
for url in urls:
    parts = urlsplit(url)
    if parts.hostname != "sph.emory.edu" or not parts.path.startswith("/profile/phd-student/"):
        continue
    if json.dumps(url) in block:
        continue

    slug = parts.path.rstrip("/").split("/")[-1]
    key = f"Rollins PhD profile: {slug}"
    entries.append(f"    {json.dumps(key)}: {json.dumps(url)},")

if not entries:
    print("No new profile URLs to add.")
else:
    updated = source[:end] + "\n" + "\n".join(entries) + source[end:]
    compile(updated, str(script_path), "exec")  # Check syntax before saving.

    backup_path = Path(str(script_path) + ".bak")
    if not backup_path.exists():
        backup_path.write_text(source, encoding="utf-8")

    script_path.write_text(updated, encoding="utf-8")
    print(f"Added {len(entries)} profile URLs to {script_path}")
    print(f"Backup: {backup_path}")
PY
