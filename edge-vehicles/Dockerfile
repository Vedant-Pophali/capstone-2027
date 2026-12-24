FROM python:3.9-slim

WORKDIR /app

# Install dependencies
COPY edge-vehicles/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY edge-vehicles/ ./
COPY data/puf_crp_export.csv /app/data/puf_crp_export.csv

# Run the simulation
CMD ["python", "main.py"]
