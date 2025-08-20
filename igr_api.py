#!/usr/bin/env python3
"""
FastAPI application for IGR URL extraction and Pub/Sub publishing
Provides a Swagger UI interface for running the IGR script
"""

import asyncio
import subprocess
import sys
import os
import json
from datetime import datetime
from typing import Optional, Dict, Any
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
import uvicorn

# Import the IGR functions from linksmongo.py
from linksmongo import (
    setup_pubsub,
    connect_to_mongodb
)

# Import Playwright async API
from playwright.async_api import async_playwright

# ===========================
# FastAPI App Configuration
# ===========================
app = FastAPI(
    title="IGR URL Extraction API",
    description="API for extracting URLs from IGR website and publishing to Pub/Sub",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# ===========================
# Data Models
# ===========================


class IGRRequest(BaseModel):
    """Request model for IGR processing"""
    year: int = Field(..., ge=1900, le=2030,
                      description="Year to process (e.g., 2023)")
    village: str = Field(..., min_length=1, max_length=100,
                         description="Village name in Marathi (e.g., वरळी)")

    class Config:
        schema_extra = {
            "example": {
                "year": 2023,
                "village": "वरळी"
            }
        }


class IGRResponse(BaseModel):
    """Response model for IGR processing"""
    success: bool
    message: str
    job_id: str
    timestamp: str
    details: Dict[str, Any]


class JobStatus(BaseModel):
    """Job status model"""
    job_id: str
    status: str
    progress: str
    start_time: str
    end_time: Optional[str]
    details: Dict[str, Any]


# ===========================
# Global Variables
# ===========================
# Hardcoded values from the original script
DISTRICT_NAME = "मुंबई"  # Mumbai
TALUKA_NAME = "मुंबई"   # Mumbai
ARTICLE_TYPE = "करारनामा"  # Agreement
BASE_OUTPUT_FOLDER = "links_only"
TARGET_URL = "https://pay2igr.igrmaharashtra.gov.in/eDisplay/Propertydetails/index"

# Job tracking
active_jobs: Dict[str, Dict[str, Any]] = {}

# ===========================
# Utility Functions
# ===========================


def generate_job_id() -> str:
    """Generate a unique job ID"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"igr_job_{timestamp}"


def update_job_status(job_id: str, status: str, progress: str, details: Dict[str, Any] = None):
    """Update job status"""
    if job_id in active_jobs:
        active_jobs[job_id].update({
            "status": status,
            "progress": progress,
            "last_updated": datetime.now().isoformat()
        })
        if details:
            active_jobs[job_id]["details"].update(details)


def create_output_folder(village: str, year: int) -> str:
    """Create output folder structure"""
    village_slug = village.replace(" ", "_")
    folder_path = os.path.join(
        BASE_OUTPUT_FOLDER, "links", village_slug, str(year))
    os.makedirs(folder_path, exist_ok=True)
    return folder_path

# ===========================
# Async IGR Processing Functions
# ===========================


async def async_test_login_page(year, district, taluka, village, article_type, output_folder, mongo_collection, publisher=None, topic_path=None):
    """Async version of test_login_page function"""
    MAX_RETRIES = 5
    RETRY_DELAY = 10

    for retry_attempt in range(MAX_RETRIES):
        try:
            print(
                f"\n🔄 Attempt {retry_attempt + 1}/{MAX_RETRIES} for year {year}")

            if retry_attempt > 0:
                print(f"⏳ Waiting {RETRY_DELAY} seconds before retry...")
                await asyncio.sleep(RETRY_DELAY)

            # Try to extract links
            success = await async_attempt_link_extraction(
                year, district, taluka, village, article_type, output_folder, mongo_collection, publisher, topic_path)

            if success:
                print(
                    f"✅ Successfully extracted links for year {year} on attempt {retry_attempt + 1}")
                return True
            else:
                print(
                    f"⚠️ Link extraction failed on attempt {retry_attempt + 1}")
                if retry_attempt < MAX_RETRIES - 1:
                    print("🔄 Will retry...")
                else:
                    print("❌ Max retries reached. Giving up for this year.")
                    return False

        except Exception as e:
            print(f"❌ Unexpected error on attempt {retry_attempt + 1}: {e}")
            if retry_attempt < MAX_RETRIES - 1:
                print("🔄 Will retry...")
            else:
                print("❌ Max retries reached. Giving up for this year.")
                return False

    return False


async def async_attempt_link_extraction(year, district, taluka, village, article_type, output_folder, mongo_collection, publisher=None, topic_path=None):
    """Async version of attempt_link_extraction function"""
    from linksmongo import (
        generate_dynamic_proxy_username,
        BASE_SMART_PROXY_USERNAME,
        SMART_PROXY_PASSWORD,
        SMART_PROXY_SERVER,
        TARGET_URL,
        save_links_data
    )

    async with async_playwright() as p:
        browser = None
        try:
            # Create output folder
            os.makedirs(output_folder, exist_ok=True)

            # Launch browser
            browser = await p.chromium.launch(
                headless=False,
                slow_mo=500,
                proxy={
                    "server": SMART_PROXY_SERVER,
                    "username": BASE_SMART_PROXY_USERNAME,
                    "password": SMART_PROXY_PASSWORD
                }
            )

            context = await browser.new_context(
                ignore_https_errors=True,
                accept_downloads=True
            )
            page = await context.new_page()
            await page.set_default_timeout(90000)

            print(f"   🌐 Browser launched successfully for year {year}")

            # Navigate to target URL
            if not await async_navigate_to_target(page):
                print(f"   ❌ Navigation failed for year {year}")
                return False

            # Solve CAPTCHA
            if not await async_solve_captcha_with_retry(page, year, district, taluka, village, article_type):
                print(f"   ❌ CAPTCHA solving failed for year {year}")
                return False

            # Extract links
            links_data = await async_extract_links_from_page(page)

            if not links_data:
                print(f"   ❌ No download links found for year {year}")
                return False

            # Save links
            await async_save_links_data(links_data, year, article_type, village, taluka, mongo_collection, output_folder, publisher, topic_path)

            print(
                f"   ✅ Successfully extracted and saved {len(links_data)} links for year {year}")
            return True

        except Exception as e:
            print(f"   ❌ Error for year {year}: {e}")
            return False
        finally:
            if browser:
                try:
                    await browser.close()
                    print(f"   🔒 Browser closed for year {year}")
                except Exception:
                    pass


async def async_navigate_to_target(page):
    """Async navigation to target URL"""
    try:
        print("🌐 Navigating to target URL...")
        await page.goto(TARGET_URL, wait_until="domcontentloaded")
        print("✅ Successfully navigated to target URL")
        return True
    except Exception as e:
        print(f"❌ Failed to navigate to target URL: {e}")
        return False


async def async_solve_captcha_with_retry(page, year, district, taluka, village, article_type):
    """Async CAPTCHA solving with retry logic"""
    from linksmongo import (
        solve_captcha_automatically,
        MAX_CAPTCHA_ATTEMPTS
    )

    captcha_img_locator = page.locator("#captcha-img")
    captcha_path = os.path.join('captcha_new.png')
    error_message_locator = page.locator(
        ".message.error:has-text('Invalid CAPTCHA code. Please match exact case.')")

    attempt_count = 0
    while attempt_count < MAX_CAPTCHA_ATTEMPTS:
        attempt_count += 1
        print(
            f"\n--- CAPTCHA Attempt {attempt_count}/{MAX_CAPTCHA_ATTEMPTS} ---")

        try:
            # Wait for CAPTCHA image
            await captcha_img_locator.wait_for(state="visible", timeout=30000)
            await captcha_img_locator.screenshot(path=captcha_path)

            # Solve CAPTCHA
            captcha_text = solve_captcha_automatically(captcha_path)
            if not captcha_text:
                continue

            # Fill form and submit
            await page.locator("//input[@id='cpatchaTextBox']").fill(captcha_text)
            await page.select_option("#dbselect", year)
            await page.select_option("#district_id", district)
            await page.select_option("#taluka_id", taluka)
            await page.select_option("#village_id", village)
            await page.select_option("#article_id", article_type)
            await page.locator("//input[@id='free_text']").fill(year)
            await page.locator("//button[@id='submit']").click()
            await asyncio.sleep(5)

            # Check for CAPTCHA error
            if await error_message_locator.is_visible():
                print("⚠️ Invalid CAPTCHA. Retrying...")
                await page.reload()
            else:
                print("✅ CAPTCHA solved successfully!")
                return True

        except Exception as e:
            print(f"❌ CAPTCHA error: {e}. Retrying...")
            continue

    print(f"❌ Failed to solve CAPTCHA after {MAX_CAPTCHA_ATTEMPTS} attempts")
    return False


async def async_extract_links_from_page(page):
    """Async link extraction from page"""
    try:
        print("🔍 Extracting download links...")

        # Configure results display
        await page.select_option("//select[@class='dt-input']", "All")
        await page.wait_for_load_state('networkidle', timeout=30000)
        await page.locator("#tableparty").wait_for(state="visible", timeout=30000)

        # Get download links
        download_links = await page.locator("#tableparty a.btn.btn-info").all()

        if not download_links:
            print("❌ No download links found.")
            return []

        print(f"✅ Found {len(download_links)} download links.")
        links_data = []

        for i, link_locator in enumerate(download_links):
            try:
                relative_url = await link_locator.get_attribute('href')
                if relative_url:
                    if relative_url.startswith('/'):
                        document_url = f"https://pay2igr.igrmaharashtra.gov.in{relative_url}"
                    elif relative_url.startswith('http'):
                        document_url = relative_url
                    else:
                        document_url = f"https://pay2igr.igrmaharashtra.gov.in/{relative_url}"
                    links_data.append(document_url)
                    print(f"   ✅ Link {i+1}: {document_url}")
            except Exception as e:
                print(f"   ❌ Error extracting link {i+1}: {e}")

        return links_data

    except Exception as e:
        print(f"❌ Error extracting links: {e}")
        return []


async def async_save_links_data(links_data, year, article_type, village, taluka, mongo_collection, output_folder, publisher=None, topic_path=None):
    """Async version of save_links_data"""
    from linksmongo import (
        save_links_to_json,
        save_links_to_mongodb,
        publish_urls_to_pubsub
    )

    try:
        if not links_data:
            print("⚠️ No links to save")
            return

        # Save to JSON
        save_links_to_json(links_data, output_folder, year, village)

        # Save to MongoDB
        save_links_to_mongodb(links_data, year, article_type,
                              village, taluka, mongo_collection)

        # Publish to Pub/Sub if available
        if publisher and topic_path:
            print(f"   📤 Publishing {len(links_data)} URLs to Pub/Sub...")
            published_count = publish_urls_to_pubsub(
                publisher, topic_path, links_data, year, article_type, village, taluka
            )
            if published_count > 0:
                print(
                    f"   ✅ Successfully published {published_count} URLs to Pub/Sub")
            else:
                print(f"   ⚠️ Failed to publish URLs to Pub/Sub")
        else:
            print(f"   ⚠️ Pub/Sub not available, URLs only saved to MongoDB and JSON")

        print(f"   💾 URLs saved to MongoDB, JSON, and Pub/Sub. Screenshots will be taken by fourbrowsers_pubsub.py")

    except Exception as e:
        print(f"❌ Error saving links data: {e}")
        raise

# ===========================
# Background Processing Function
# ===========================


async def process_igr_request(job_id: str, year: int, village: str):
    """Background task to process IGR request"""
    try:
        # Update job status
        update_job_status(job_id, "running", "Setting up connections...")

        # Setup Pub/Sub
        update_job_status(job_id, "running",
                          "Setting up Google Cloud Pub/Sub...")
        publisher, topic_path = setup_pubsub()
        if publisher is None:
            update_job_status(job_id, "failed", "Failed to setup Pub/Sub")
            return

        # Connect to MongoDB
        update_job_status(job_id, "running", "Connecting to MongoDB...")
        mongo_collection = connect_to_mongodb()
        if mongo_collection is None:
            update_job_status(job_id, "failed", "Failed to connect to MongoDB")
            return

        # Create output folder
        update_job_status(job_id, "running", "Creating output folder...")
        output_folder = create_output_folder(village, year)

        # Process the request
        update_job_status(job_id, "running",
                          f"Processing year {year} for village {village}...")

        success = await async_test_login_page(
            year=str(year),
            district=DISTRICT_NAME,
            taluka=TALUKA_NAME,
            village=village,
            article_type=ARTICLE_TYPE,
            output_folder=output_folder,
            mongo_collection=mongo_collection,
            publisher=publisher,
            topic_path=topic_path
        )

        if success:
            update_job_status(
                job_id,
                "completed",
                f"Successfully processed year {year} for village {village}",
                {
                    "year": year,
                    "village": village,
                    "district": DISTRICT_NAME,
                    "taluka": TALUKA_NAME,
                    "article_type": ARTICLE_TYPE,
                    "output_folder": output_folder,
                    "status": "success"
                }
            )
        else:
            update_job_status(
                job_id,
                "failed",
                f"Failed to process year {year} for village {village}",
                {
                    "year": year,
                    "village": village,
                    "error": "Processing failed after all retries"
                }
            )

    except Exception as e:
        update_job_status(
            job_id,
            "failed",
            f"Error processing request: {str(e)}",
            {
                "error": str(e),
                "error_type": type(e).__name__
            }
        )

# ===========================
# API Endpoints
# ===========================


@app.get("/", tags=["Root"])
async def root():
    """Root endpoint"""
    return {
        "message": "IGR URL Extraction API",
        "version": "1.0.0",
        "docs": "/docs",
        "status": "running"
    }


@app.get("/health", tags=["Health"])
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "active_jobs": len(active_jobs)
    }


@app.post("/process", response_model=IGRResponse, tags=["Processing"])
async def process_igr(request: IGRRequest, background_tasks: BackgroundTasks):
    """
    Process IGR request for a specific year and village

    - **year**: Year to process (e.g., 2023)
    - **village**: Village name in Marathi (e.g., वरळी)

    The system will:
    1. Extract URLs from IGR website
    2. Save to MongoDB
    3. Publish to Google Cloud Pub/Sub
    4. Return a job ID for tracking
    """
    try:
        # Generate job ID
        job_id = generate_job_id()

        # Initialize job tracking
        active_jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": "Job queued for processing",
            "start_time": datetime.now().isoformat(),
            "end_time": None,
            "details": {
                "year": request.year,
                "village": request.village,
                "district": DISTRICT_NAME,
                "taluka": TALUKA_NAME,
                "article_type": ARTICLE_TYPE,
                "request_time": datetime.now().isoformat()
            }
        }

        # Add background task
        background_tasks.add_task(
            process_igr_request,
            job_id,
            request.year,
            request.village
        )

        return IGRResponse(
            success=True,
            message=f"IGR processing started for year {request.year} and village {request.village}",
            job_id=job_id,
            timestamp=datetime.now().isoformat(),
            details={
                "year": request.year,
                "village": request.village,
                "district": DISTRICT_NAME,
                "taluka": TALUKA_NAME,
                "article_type": ARTICLE_TYPE,
                "status": "queued"
            }
        )

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to start processing: {str(e)}"
        )


@app.get("/status/{job_id}", response_model=JobStatus, tags=["Monitoring"])
async def get_job_status(job_id: str):
    """
    Get the status of a specific job

    - **job_id**: The job ID returned from the /process endpoint
    """
    if job_id not in active_jobs:
        raise HTTPException(
            status_code=404,
            detail=f"Job {job_id} not found"
        )

    job = active_jobs[job_id]
    return JobStatus(
        job_id=job["job_id"],
        status=job["status"],
        progress=job["progress"],
        start_time=job["start_time"],
        end_time=job.get("end_time"),
        details=job["details"]
    )


@app.get("/jobs", tags=["Monitoring"])
async def list_jobs():
    """List all active jobs"""
    return {
        "total_jobs": len(active_jobs),
        "jobs": [
            {
                "job_id": job["job_id"],
                "status": job["status"],
                "progress": job["progress"],
                "start_time": job["start_time"],
                "last_updated": job.get("last_updated")
            }
            for job in active_jobs.values()
        ]
    }


@app.delete("/jobs/{job_id}", tags=["Management"])
async def cancel_job(job_id: str):
    """
    Cancel a specific job (if it's still running)

    - **job_id**: The job ID to cancel
    """
    if job_id not in active_jobs:
        raise HTTPException(
            status_code=404,
            detail=f"Job {job_id} not found"
        )

    job = active_jobs[job_id]
    if job["status"] in ["completed", "failed"]:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel job {job_id} - status is {job['status']}"
        )

    # Mark job as cancelled
    job["status"] = "cancelled"
    job["progress"] = "Job cancelled by user"
    job["end_time"] = datetime.now().isoformat()

    return {
        "success": True,
        "message": f"Job {job_id} cancelled successfully",
        "job_id": job_id
    }


@app.get("/config", tags=["Configuration"])
async def get_config():
    """Get current system configuration"""
    return {
        "district": DISTRICT_NAME,
        "taluka": TALUKA_NAME,
        "article_type": ARTICLE_TYPE,
        "base_output_folder": BASE_OUTPUT_FOLDER,
        "hardcoded_values": {
            "district": DISTRICT_NAME,
            "taluka": TALUKA_NAME,
            "article_type": ARTICLE_TYPE
        },
        "note": "These values are hardcoded as per the original script configuration"
    }

# ===========================
# Error Handlers
# ===========================


@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    """Global exception handler"""
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "detail": str(exc),
            "timestamp": datetime.now().isoformat()
        }
    )

# ===========================
# Startup and Shutdown Events
# ===========================


@app.on_event("startup")
async def startup_event():
    """Application startup event"""
    print("🚀 IGR API starting up...")
    print("📚 Swagger UI available at: http://localhost:8000/docs")
    print("📖 ReDoc available at: http://localhost:8000/redoc")


@app.on_event("shutdown")
async def shutdown_event():
    """Application shutdown event"""
    print("🛑 IGR API shutting down...")

# ===========================
# Main Entry Point
# ===========================
if __name__ == "__main__":
    print("🔧 Starting IGR FastAPI application...")
    print("📋 Available endpoints:")
    print("   - POST /process - Start IGR processing")
    print("   - GET /status/{job_id} - Check job status")
    print("   - GET /jobs - List all jobs")
    print("   - DELETE /jobs/{job_id} - Cancel job")
    print("   - GET /config - View configuration")
    print("   - GET /docs - Swagger UI")
    print("   - GET /redoc - ReDoc documentation")

    uvicorn.run(
        "igr_api:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info"
    )
