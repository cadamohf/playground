FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY data ./data
COPY src ./src

ENV PORT=8080
ENV TRIP_DATA_DIR=/app/data

EXPOSE 8080
CMD ["python", "-m", "src.app"]
