#!/usr/bin/env bash

# Exit immediately if a command exits with a non-zero status.
set -o errexit

# 1. Install Dependencies
pip install -r requirements.txt

# 2. Collect Static Files (Needed for the Django Admin)
python manage.py collectstatic --no-input

# 3. Apply Migrations (Runs against Supabase via DATABASE_URL)
python manage.py migrate