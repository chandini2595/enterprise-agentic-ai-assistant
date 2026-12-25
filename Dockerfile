# Dockerfile for Hugging Face Spaces (Docker SDK)
# Spaces expects the app to listen on port 7860.

FROM python:3.11-slim

WORKDIR /app

# Install dependencies first so Docker caches this layer
COPY requirements_12.txt .
RUN pip install --no-cache-dir -r requirements_12.txt

# Copy the rest of the project
COPY . .

# HF Spaces convention
EXPOSE 7860

# Launch the FastAPI app
CMD ["uvicorn", "main_10:app", "--host", "0.0.0.0", "--port", "7860"]
