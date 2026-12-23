FROM python:3.12-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY 8311-ha-bridge.py .
COPY custom_components/was110_8311/onu.py custom_components/was110_8311/

# Run the application
CMD ["python3", "-u", "8311-ha-bridge.py"]
