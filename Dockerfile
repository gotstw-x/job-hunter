FROM python:3.11-slim

# 安装系统依赖（WeasyPrint + Playwright 需要）
RUN apt-get update && apt-get install -y --no-install-recommends \
    # WeasyPrint PDF 渲染依赖
    libpango-1.0-0 libpangocairo-1.0-0 libcairo2 libgdk-pixbuf2.0-0 \
    libffi-dev shared-mime-info \
    # Playwright Chromium 依赖
    libnss3 libatk1.0-0 libatk-bridge2.0-0 libcups2 libxkbcommon0 \
    libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 libasound2 \
    fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN playwright install chromium --with-deps

COPY . .

# 创建数据目录
RUN mkdir -p /app/data /app/output

# 默认以常驻调度模式启动
CMD ["python", "main.py"]
