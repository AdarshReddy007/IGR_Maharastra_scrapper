# 🚀 IGR FastAPI Application

A FastAPI-based web API for the IGR (Indian Government Records) URL extraction and Pub/Sub publishing system.

## 📋 Overview

This FastAPI application provides a **Swagger UI interface** for running the IGR script with input fields for:

- **Year** (e.g., 2023)
- **Village** (e.g., वरळी - Varli)

The system automatically handles:

- URL extraction from IGR website
- MongoDB storage
- Google Cloud Pub/Sub publishing
- Background job processing
- Real-time status monitoring

## 🏗️ Architecture

```
FastAPI → Swagger UI → User Input (Year + Village) → Background Processing → IGR Script
    ↓
Job Tracking → Status Monitoring → MongoDB + Pub/Sub
```

## 🔧 Prerequisites

### 1. Python Dependencies

```bash
# Install FastAPI requirements
pip install -r requirements_fastapi.txt

# Install main IGR system requirements
pip install -r requirements.txt
```

### 2. Required Files

- ✅ `igr_api.py` - FastAPI application
- ✅ `linksmongo.py` - IGR processing logic
- ✅ `config.py` - Configuration file
- ✅ `realm-cloud-465308-3a987e6daba3.json` - Google Cloud credentials
- ✅ `captcha_solver.py` - CAPTCHA solving module

### 3. Google Cloud Setup

- Google Cloud Project with Pub/Sub enabled
- Service account with Pub/Sub permissions
- Credentials JSON file in project root

## 🚀 Quick Start

### 1. Start the API Server

```bash
python igr_api.py
```

### 2. Access Swagger UI

Open your browser and go to:

```
http://localhost:8000/docs
```

### 3. Use the API

1. **Click on POST /process**
2. **Click "Try it out"**
3. **Enter your data:**
   ```json
   {
     "year": 2023,
     "village": "वरळी"
   }
   ```
4. **Click "Execute"**

## 📚 API Endpoints

### 🔄 Processing

- **`POST /process`** - Start IGR processing job
- **`GET /status/{job_id}`** - Check job status
- **`GET /jobs`** - List all jobs
- **`DELETE /jobs/{job_id}`** - Cancel running job

### 📊 Monitoring

- **`GET /`** - Root endpoint
- **`GET /health`** - Health check
- **`GET /config`** - View system configuration

### 📖 Documentation

- **`/docs`** - Swagger UI (Interactive API docs)
- **`/redoc`** - ReDoc (Alternative documentation)

## 🎯 Usage Examples

### 1. Start Processing

```bash
curl -X POST "http://localhost:8000/process" \
     -H "Content-Type: application/json" \
     -d '{
       "year": 2023,
       "village": "वरळी"
     }'
```

**Response:**

```json
{
  "success": true,
  "message": "IGR processing started for year 2023 and village वरळी",
  "job_id": "igr_job_20231201_143022",
  "timestamp": "2023-12-01T14:30:22.123456",
  "details": {
    "year": 2023,
    "village": "वरळी",
    "district": "मुंबई",
    "taluka": "मुंबई",
    "article_type": "करारनामा",
    "status": "queued"
  }
}
```

### 2. Check Job Status

```bash
curl "http://localhost:8000/status/igr_job_20231201_143022"
```

**Response:**

```json
{
  "job_id": "igr_job_20231201_143022",
  "status": "running",
  "progress": "Processing year 2023 for village वरळी...",
  "start_time": "2023-12-01T14:30:22.123456",
  "end_time": null,
  "details": {
    "year": 2023,
    "village": "वरळी",
    "district": "मुंबई",
    "taluka": "मुंबई",
    "article_type": "करारनामा",
    "request_time": "2023-12-01T14:30:22.123456"
  }
}
```

### 3. List All Jobs

```bash
curl "http://localhost:8000/jobs"
```

### 4. Cancel Job

```bash
curl -X DELETE "http://localhost:8000/jobs/igr_job_20231201_143022"
```

## 🔍 Field Analysis from IGR Website

Based on the codebase analysis, the IGR website uses these form fields:

| Field            | HTML ID        | Value      | Description                 |
| ---------------- | -------------- | ---------- | --------------------------- |
| **Year**         | `#dbselect`    | User Input | Year to search (e.g., 2023) |
| **District**     | `#district_id` | `मुंबई`    | Hardcoded as Mumbai         |
| **Taluka**       | `#taluka_id`   | `मुंबई`    | Hardcoded as Mumbai         |
| **Village**      | `#village_id`  | User Input | Village name in Marathi     |
| **Article Type** | `#article_id`  | `करारनामा` | Hardcoded as Agreement      |

## 🎨 Swagger UI Features

### Interactive Documentation

- **Try it out** buttons for each endpoint
- **Request/Response examples**
- **Schema validation**
- **Real-time testing**

### Input Validation

- **Year**: 1900-2030 range
- **Village**: 1-100 characters
- **Automatic error handling**

## 📊 Job Status Tracking

### Status Types

- **`queued`** - Job waiting to start
- **`running`** - Currently processing
- **`completed`** - Successfully finished
- **`failed`** - Processing failed
- **`cancelled`** - User cancelled

### Progress Updates

Real-time progress messages:

- "Setting up connections..."
- "Setting up Google Cloud Pub/Sub..."
- "Connecting to MongoDB..."
- "Processing year X for village Y..."

## 🔧 Configuration

### Hardcoded Values

```python
DISTRICT_NAME = "मुंबई"      # Mumbai
TALUKA_NAME = "मुंबई"       # Mumbai
ARTICLE_TYPE = "करारनामा"    # Agreement
BASE_OUTPUT_FOLDER = "links_only"
```

### View Configuration

```bash
curl "http://localhost:8000/config"
```

## 🚨 Error Handling

### Common Errors

- **400 Bad Request** - Invalid input data
- **404 Not Found** - Job ID not found
- **500 Internal Server Error** - Processing failures

### Error Response Format

```json
{
  "detail": "Error description",
  "timestamp": "2023-12-01T14:30:22.123456"
}
```

## 📁 Output Structure

```
links_only/
├── links/
│   └── वरळी/           # Village name
│       └── 2023/       # Year
│           └── document_links_वरळी_2023.json
```

## 🔄 Background Processing

- **Asynchronous processing** - API responds immediately
- **Job queuing** - Multiple requests handled
- **Status tracking** - Real-time progress updates
- **Error recovery** - Automatic retry logic

## 🧪 Testing

### 1. Health Check

```bash
curl "http://localhost:8000/health"
```

### 2. Configuration Check

```bash
curl "http://localhost:8000/config"
```

### 3. Process Test

```bash
curl -X POST "http://localhost:8000/process" \
     -H "Content-Type: application/json" \
     -d '{"year": 2023, "village": "वरळी"}'
```

## 🚀 Production Deployment

### 1. Environment Variables

```bash
export GOOGLE_APPLICATION_CREDENTIALS="path/to/credentials.json"
export MONGO_URI="your_mongodb_connection_string"
```

### 2. Gunicorn (Recommended)

```bash
pip install gunicorn
gunicorn igr_api:app -w 4 -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:8000
```

### 3. Docker

```dockerfile
FROM python:3.9
WORKDIR /app
COPY requirements_fastapi.txt .
RUN pip install -r requirements_fastapi.txt
COPY . .
CMD ["uvicorn", "igr_api:app", "--host", "0.0.0.0", "--port", "8000"]
```

## 🔍 Troubleshooting

### Common Issues

#### 1. Import Errors

```bash
# Ensure all dependencies are installed
pip install -r requirements_fastapi.txt
pip install -r requirements.txt
```

#### 2. Google Cloud Credentials

```bash
# Check if credentials file exists
ls -la realm-cloud-465308-3a987e6daba3.json
```

#### 3. MongoDB Connection

```bash
# Test MongoDB connection
python -c "from linksmongo import connect_to_mongodb; print(connect_to_mongodb())"
```

#### 4. Port Already in Use

```bash
# Kill process using port 8000
lsof -ti:8000 | xargs kill -9
```

## 📚 Additional Resources

- **FastAPI Documentation**: https://fastapi.tiangolo.com/
- **Swagger UI**: https://swagger.io/tools/swagger-ui/
- **IGR Website**: https://pay2igr.igrmaharashtra.gov.in/
- **Google Cloud Pub/Sub**: https://cloud.google.com/pubsub

## 🤝 Support

For issues or questions:

1. Check the troubleshooting section
2. Verify all prerequisites are met
3. Check the job status for detailed error messages
4. Review the logs in the terminal

---

**🎉 Happy IGR Processing with FastAPI!**
