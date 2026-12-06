#!/usr/bin/env bash
# 本地启动 Web 服务（无需 ElasticSearch，检索直接使用 SQLite 知识库）
set -e
cd "$(dirname "$0")/.."

if [ ! -d ".venv" ]; then
  echo ">>> 创建 Python 虚拟环境..."
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

mkdir -p data uploads
[ -f .env ] || cp .env.example .env

python manage.py migrate --noinput
python manage.py seed_defaults 2>/dev/null || true

echo ""
echo ">>> 启动 Web：http://localhost:8000"
echo ">>> 同时启动 SuperBrain 协作队列 worker，按 Ctrl+C 一起停止"
python manage.py brain_worker --concurrency 2 &
brain_worker_pid=$!
cleanup_brain() { kill "$brain_worker_pid" 2>/dev/null || true; }
trap cleanup_brain EXIT INT TERM
python manage.py runserver 0.0.0.0:8000
