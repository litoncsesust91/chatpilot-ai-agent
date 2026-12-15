postgresql://postgres:Sy5@zswa699@db.bgwawxgbmnqsghpyeagw.supabase.co:5432/postgres
host: db.bgwawxgbmnqsghpyeagw.supabase.co
port: 5432
database: postgres
user: postgres

secret: da86f38d8b23260082c5dffcc1e1e16e3MYNvmitCDk4SL4Z699kWlN2kW6


database password: MezZFoKfIqDJdxxlydXWE
openai api key: YOUR_OPENAI_API_KEY


docker command: /bin/sh -c alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}

postgresql://postgres.bgwawxgbmnqsghpyeagw:MezZFoKfIqDJdxxlydXWE@aws-1-eu-central-1.pooler.supabase.com:5432/postgres

host=aws-1-eu-central-1.pooler.supabase.com
port=5432
database=postgres
user=postgres.bgwawxgbmnqsghpyeagw