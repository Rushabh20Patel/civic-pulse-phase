
# Team Python Pipeline

A simple Python project with a Python 3.11+ environment, Docker support, and a one-command pipeline.

## Requirements

- Python 3.11 or higher
- Docker (optional)

## Setup

Create a virtual environment:

```powershell
python -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
pip install -r requirements.txt
```

## Run the pipeline

```powershell
python pipeline/main.py
```

Expected output:

Hello! Python pipeline executed successfully.
