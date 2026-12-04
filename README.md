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
