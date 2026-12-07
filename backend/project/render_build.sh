#!/bin/bash
# NOT SUPPORTED: see the note at the top of render.yaml and
# docs/PRODUCTION_DEPLOYMENT_GUIDE.md.
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput