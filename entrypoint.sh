#!/bin/bash
set -e

mkdir -p /app/data /app/uploads /app/staticfiles

echo "Running migrations..."
python manage.py migrate --noinput

echo "Collecting static files..."
python manage.py collectstatic --noinput

echo "Ensuring system categories..."
python manage.py seed_defaults 2>/dev/null || true

echo "Starting server..."
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 2 --worker-class gthread --threads 4 --timeout 300
