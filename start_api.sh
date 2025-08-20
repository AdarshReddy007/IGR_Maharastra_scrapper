#!/bin/bash

echo "🚀 Starting IGR FastAPI Application..."
echo "======================================"

# Check if Python is available
if ! command -v python3 &> /dev/null; then
    echo "❌ Python3 is not installed or not in PATH"
    exit 1
fi

# Check if required files exist
if [ ! -f "igr_api.py" ]; then
    echo "❌ igr_api.py not found in current directory"
    exit 1
fi

if [ ! -f "linksmongo.py" ]; then
    echo "❌ linksmongo.py not found in current directory"
    exit 1
fi

if [ ! -f "realm-cloud-465308-3a987e6daba3.json" ]; then
    echo "❌ Google Cloud credentials file not found"
    echo "Please ensure realm-cloud-465308-3a987e6daba3.json is in the current directory"
    exit 1
fi

# Check if FastAPI dependencies are installed
echo "🔍 Checking FastAPI dependencies..."
python3 -c "import fastapi, uvicorn" 2>/dev/null
if [ $? -ne 0 ]; then
    echo "⚠️ FastAPI dependencies not installed. Installing now..."
    pip3 install -r requirements_fastapi.txt
    if [ $? -ne 0 ]; then
        echo "❌ Failed to install FastAPI dependencies"
        exit 1
    fi
fi

echo "✅ All dependencies are ready"
echo ""
echo "🌐 Starting FastAPI server..."
echo "📚 Swagger UI will be available at: http://localhost:8000/docs"
echo "📖 ReDoc will be available at: http://localhost:8000/redoc"
echo ""
echo "Press Ctrl+C to stop the server"
echo "======================================"

# Start the FastAPI application
python3 igr_api.py 