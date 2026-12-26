FROM python:3.12-slim

WORKDIR /app

# Create non-root user for container security
RUN useradd --create-home --shell /bin/bash appuser

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml README.md run_pipeline.py run_web.py ./
COPY src ./src
COPY data ./data
COPY output ./output

RUN chown -R appuser:appuser /app
USER appuser

ENV SALES_WEB_HOST=0.0.0.0
ENV SALES_COOKIE_SECURE=1
ENV PORT=8000
EXPOSE 8000

CMD ["python", "run_web.py"]
