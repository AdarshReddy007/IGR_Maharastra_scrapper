# IGR Screenshot Processor with Google Cloud Pub/Sub and IP Rotation

This system implements a distributed architecture for processing IGR (Indian Government Records) URLs with automatic IP rotation and Google Cloud Pub/Sub integration.

## 🏗️ Architecture Overview

```
linksmongo.py → MongoDB → pubsub_publisher.py → Google Cloud Pub/Sub → fourbrowsers_pubsub.py
```

1. **linksmongo.py**: Fetches URLs from IGR website and saves to MongoDB
2. **pubsub_publisher.py**: Reads URLs from MongoDB and publishes to Pub/Sub in batches
3. **fourbrowsers_pubsub.py**: Consumes URLs from Pub/Sub and processes with IP rotation

## 🔑 Key Features

- **IP Rotation**: Changes IP after every 5 URLs processed
- **Batch Processing**: Groups URLs into batches for efficient processing
- **Google Cloud Pub/Sub**: Distributed message queuing for scalability
- **MongoDB Integration**: Persistent storage and status tracking
- **Automatic Screenshots**: Captures both pages of documents
- **Error Handling**: Comprehensive error tracking and retry logic

## 📋 Prerequisites

1. **Google Cloud Project**: Set up with Pub/Sub API enabled
2. **Service Account**: Use the provided `realm-cloud-465308-3a987e6daba3.json`
3. **MongoDB**: Access to the configured MongoDB instance
4. **Python Dependencies**: Install required packages

## 🚀 Installation

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Verify Google Cloud Credentials

Ensure `realm-cloud-465308-3a987e6daba3.json` is in your project root.

### 3. Test MongoDB Connection

Verify MongoDB connection details in the scripts.

## 📖 Usage Guide

### Step 1: Fetch URLs and Save to MongoDB

Run `linksmongo.py` to fetch URLs from IGR website:

```bash
python linksmongo.py
```

This will:

- Login to IGR website
- Solve CAPTCHA automatically
- Extract document URLs
- Save URLs to MongoDB with status "urls-fetched"

### Step 2: Publish URLs to Pub/Sub

Run `pubsub_publisher.py` to distribute URLs:

```bash
python pubsub_publisher.py
```

This will:

- Read URLs from MongoDB
- Group them into batches of 5 (for IP rotation)
- Publish batches to Google Cloud Pub/Sub
- Update MongoDB status to "published-to-pubsub"

### Step 3: Process URLs with IP Rotation

Run `fourbrowsers_pubsub.py` to consume and process URLs:

```bash
python fourbrowsers_pubsub.py
```

This will:

- Listen for Pub/Sub messages
- Process URLs in batches of 5 with the same IP
- Change IP after each batch of 5 URLs
- Take screenshots of documents
- Update MongoDB with processing results

## ⚙️ Configuration

### IP Rotation Settings

```python
# In fourbrowsers_pubsub.py
URLS_PER_IP = 5  # Number of URLs per IP before changing
```

### Pub/Sub Configuration

```python
# Google Cloud Pub/Sub Configuration
GOOGLE_APPLICATION_CREDENTIALS = "realm-cloud-465308-3a987e6daba3.json"
PROJECT_ID = "realm-cloud-465308"
TOPIC_NAME = "igr-urls-topic"
SUBSCRIPTION_NAME = "igr-urls-subscription"
```

### MongoDB Configuration

```python
MONGO_URI = "mongodb+srv://varshinir:6xTu4HjqF010zk3D@realm.bkeia.mongodb.net/test?retryWrites=true&w=majority"
MONGO_DB = "test"
MONGO_COLLECTION = "urls3"
```

## 🔄 IP Rotation Logic

The system implements SmartProxy IP rotation:

1. **Batch Grouping**: URLs are grouped into batches of 5
2. **IP Assignment**: Each batch gets a new IP address
3. **Browser Context**: New browser context for each IP batch
4. **Proxy Rotation**: Dynamic proxy username generation per batch

```python
def process_url_batch_with_ip_rotation(urls, output_folder, log_file, batch_id):
    # Group URLs into IP rotation batches
    ip_batches = []
    for i in range(0, len(urls), URLS_PER_IP):
        ip_batch = urls[i:i + URLS_PER_IP]
        ip_batches.append(ip_batch)

    # Process each IP batch with new browser context (new IP)
    for ip_batch_idx, ip_batch in enumerate(ip_batches, 1):
        process_ip_batch(ip_batch, output_folder, log_file, batch_id, ip_batch_idx)
```

## 📊 Status Tracking

### MongoDB Document Statuses

- `urls-fetched`: URLs extracted from IGR website
- `published-to-pubsub`: URLs published to Pub/Sub
- `screenshot-completed`: Screenshots taken successfully
- `screenshot-failed`: Screenshot processing failed

### Processing Results

Each processed record includes:

- Screenshot paths (page 1 & 2)
- Processing status and error details
- Timestamp and browser information
- IP batch assignment

## 🗂️ Output Structure

```
four_scraped_property_records_pubsub/
├── process_log.txt
├── screenshots/
│   └── batch_1/
│       ├── browserbatch1_batch_1_ip1_url1_page1.png
│       └── browserbatch1_batch_1_ip1_url1_page2.png
└── results/
    └── batch_1/
        └── record_batch_1_ip1_url1_20241201_143022.json
```

## 🚨 Error Handling

### CAPTCHA Errors

- Automatic retry with new CAPTCHA
- OCR-based solution with image preprocessing

### Network Errors

- Timeout handling with retry logic
- Proxy rotation on connection failures

### Processing Errors

- Individual URL failure tracking
- Batch-level error isolation
- MongoDB status updates

## 🔧 Troubleshooting

### Common Issues

1. **Google Cloud Authentication**

   - Verify service account JSON file exists
   - Check Pub/Sub API is enabled
   - Verify project ID matches

2. **MongoDB Connection**

   - Check connection string
   - Verify network access
   - Test with MongoDB client

3. **Proxy Issues**
   - Verify SmartProxy credentials
   - Check proxy server availability
   - Monitor IP rotation logs

### Debug Mode

Enable detailed logging by checking:

- `process_log.txt` files
- Console output with emoji indicators
- MongoDB document status updates

## 📈 Performance Optimization

### Batch Sizing

- Adjust `URLS_PER_IP` based on proxy performance
- Monitor IP rotation frequency
- Balance between efficiency and IP usage

### Concurrency

- Single browser per IP batch
- Sequential processing within batches
- Parallel processing across different IPs

### Resource Management

- Automatic browser cleanup
- Screenshot storage optimization
- Memory-efficient image processing

## 🔐 Security Considerations

- Service account credentials are sensitive
- Proxy credentials should be secured
- MongoDB connection strings contain credentials
- Consider environment variables for production

## 📝 Monitoring and Logging

### Log Files

- `process_log.txt`: Detailed processing logs
- Console output: Real-time status updates
- MongoDB: Persistent status tracking

### Metrics to Monitor

- URLs processed per hour
- IP rotation frequency
- Error rates by type
- Screenshot success rate

## 🚀 Scaling Considerations

### Horizontal Scaling

- Multiple instances of `fourbrowsers_pubsub.py`
- Pub/Sub handles load balancing
- MongoDB handles concurrent updates

### Vertical Scaling

- Increase `MAX_URLS_PER_BATCH` in publisher
- Adjust `URLS_PER_IP` for proxy capacity
- Optimize browser performance settings

## 📞 Support

For issues or questions:

1. Check log files for error details
2. Verify configuration settings
3. Test individual components
4. Monitor MongoDB document statuses

## 🔄 Workflow Summary

1. **Extract**: `linksmongo.py` → IGR Website → MongoDB
2. **Distribute**: `pubsub_publisher.py` → MongoDB → Pub/Sub
3. **Process**: `fourbrowsers_pubsub.py` → Pub/Sub → Screenshots + MongoDB
4. **Monitor**: Check logs, MongoDB statuses, and output files

This system provides a robust, scalable solution for processing IGR documents with automatic IP rotation and distributed processing capabilities.
