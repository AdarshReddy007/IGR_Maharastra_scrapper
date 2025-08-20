import time
import random
import string
import os
import json
from datetime import datetime
from typing import List, Dict
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError, Error as PlaywrightError
from PIL import Image, ImageEnhance
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from google.cloud import pubsub_v1
from google.oauth2 import service_account

from captcha_solver import extract_text_from_image

# ===========================
# MongoDB Configuration
# ===========================
MONGO_URI = "mongodb+srv://varshinir:6xTu4HjqF010zk3D@realm.bkeia.mongodb.net/test?retryWrites=true&w=majority"
MONGO_DB = "test"
MONGO_COLLECTION = "urls3"

# ===========================
# Proxy credentials
# ===========================
BASE_THORDATA_PROXY_USERNAME = "td-customer-hdXMhtuot8ni-country-in-state-maharashtra"
THORDATA_PROXY_PASSWORD = "iyHxHphyuy3i"
THORDATA_PROXY_SERVER = "42q6t9rp.as.thordata.net:9999"

BASE_SMART_PROXY_USERNAME = "verificationuser"
SMART_PROXY_PASSWORD = "dJfA1cdMOpb60v5rau"
SMART_PROXY_SERVER = "gate.decodo.com:7000"

TARGET_URL = "https://pay2igr.igrmaharashtra.gov.in/eDisplay/Propertydetails/index"

# ===========================
# Google Cloud Pub/Sub Configuration
# ===========================
GOOGLE_APPLICATION_CREDENTIALS = "realm-cloud-465308-3a987e6daba3.json"
PROJECT_ID = "realm-cloud-465308"
TOPIC_NAME = "igr-urls-topic"
SUBSCRIPTION_NAME = "igr-urls-subscription"

# ===========================
# Retry Configuration
# ===========================
MAX_RETRIES = 5  # Maximum number of retries for Playwright errors
RETRY_DELAY = 10  # Seconds to wait between retries
MAX_CAPTCHA_ATTEMPTS = 10  # Maximum CAPTCHA solving attempts per session

# ===========================
# Google Cloud Pub/Sub Setup
# ===========================


def setup_pubsub():
    """Setup Google Cloud Pub/Sub client and topic"""
    try:
        # Set credentials
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = GOOGLE_APPLICATION_CREDENTIALS

        # Initialize publisher client
        publisher = pubsub_v1.PublisherClient()

        # Get topic path
        topic_path = publisher.topic_path(PROJECT_ID, TOPIC_NAME)

        # Create topic if it doesn't exist
        try:
            publisher.get_topic(request={"topic": topic_path})
            print(f"✅ Topic {TOPIC_NAME} already exists")
        except Exception:
            publisher.create_topic(request={"name": topic_path})
            print(f"✅ Created topic {TOPIC_NAME}")

        return publisher, topic_path

    except Exception as e:
        print(f"❌ Error setting up Pub/Sub: {e}")
        return None, None

# ===========================
# MongoDB Connection
# ===========================


def connect_to_mongodb():
    try:
        client = MongoClient(MONGO_URI)
        db = client[MONGO_DB]
        collection = db[MONGO_COLLECTION]
        # Test connection
        client.admin.command('ismaster')
        print("✅ Connected to MongoDB successfully")
        return collection
    except PyMongoError as e:
        print(f"❌ MongoDB connection error: {e}")
        return None

# ===========================
# Convert MongoDB Documents to JSON-Serializable Format
# ===========================


def convert_url_to_serializable(url: str, year: str, document_type: str, village: str, taluka: str) -> Dict:
    """Convert URL data to JSON-serializable format for Pub/Sub"""
    return {
        "url": url,
        "document_url": url,
        "year": year,
        "document_type": document_type,
        "village": village,
        "taluka": taluka,
        "timestamp": datetime.now().isoformat(),
        "status": "urls-fetched",
        "pubsub_ready": True,
        "batch_processed": False
    }

# ===========================
# Publish URLs to Pub/Sub
# ===========================


def publish_urls_to_pubsub(publisher, topic_path: str, urls: List[str], year: str, document_type: str, village: str, taluka: str, batch_size: int = 5):
    """Publish URLs directly to Pub/Sub in batches for IP rotation"""
    try:
        total_published = 0

        # Group URLs into batches for IP rotation
        for i in range(0, len(urls), batch_size):
            batch = urls[i:i + batch_size]
            batch_id = f"batch_{i//batch_size + 1}"

            print(
                f"   📦 Publishing batch {batch_id} ({len(batch)} URLs) to Pub/Sub")

            # Convert URLs to serializable format
            serializable_batch = []
            for url in batch:
                serializable_url = convert_url_to_serializable(
                    url, year, document_type, village, taluka)
                serializable_batch.append(serializable_url)

            # Create batch message
            batch_message = {
                "batch_id": batch_id,
                "urls": serializable_batch,
                "batch_size": len(batch),
                "timestamp": datetime.now().isoformat(),
                "total_batches": (len(urls) + batch_size - 1) // batch_size,
                "current_batch": i//batch_size + 1
            }

            # Convert to JSON string with error handling
            try:
                message_data = json.dumps(
                    batch_message, ensure_ascii=False, default=str).encode("utf-8")
            except Exception as e:
                print(f"   ❌ JSON serialization error: {e}")
                print(
                    f"   🔄 Skipping batch {batch_id} due to serialization error")
                continue

            # Publish to Pub/Sub
            future = publisher.publish(topic_path, data=message_data)
            message_id = future.result()

            print(
                f"   ✅ Published batch {batch_id} with message ID: {message_id}")
            total_published += len(batch)

            # Small delay between batches
            time.sleep(0.5)

        print(
            f"   🎉 Successfully published {total_published} URLs to Pub/Sub in {(len(urls) + batch_size - 1) // batch_size} batches")
        return total_published

    except Exception as e:
        print(f"   ❌ Error publishing to Pub/Sub: {e}")
        return 0

# ===========================
# Save Links to MongoDB
# ===========================


def save_links_to_mongodb(links_data, year, document_type, village, taluka, collection):
    if collection is None:
        print("❌ No MongoDB connection available")
        return False

    try:
        documents_to_insert = []
        for url in links_data:
            document = {
                "url": url,
                "document_url": url,  # Add document_url field for Pub/Sub compatibility
                "year": year,
                "document_type": document_type,
                "village": village,
                "taluka": taluka,
                "timestamp": datetime.now(),
                "status": "urls-fetched",
                "pubsub_ready": True,  # Mark as ready for Pub/Sub
                "batch_processed": False  # Track if processed in batches
            }
            documents_to_insert.append(document)

        if documents_to_insert:
            result = collection.insert_many(documents_to_insert)
            print(
                f"   💾 Saved {len(result.inserted_ids)} documents to MongoDB")
            print(f"   📤 URLs are ready for Pub/Sub distribution")
            return True
        else:
            print("   ⚠️ No documents to save to MongoDB")
            return False
    except PyMongoError as e:
        print(f"   ❌ Error saving to MongoDB: {e}")
        return False

# ===========================
# Proxy Username Rotation
# ===========================


def generate_dynamic_proxy_username(base_username):
    if '-country-' in base_username:
        parts = base_username.split('-country-', 1)
        customer_id_prefix = parts[0]
        country_and_rest_suffix = '-country-' + parts[1]
    else:
        customer_id_prefix = base_username
        country_and_rest_suffix = ""
    session_id = ''.join(random.choices(
        string.ascii_lowercase + string.digits, k=8))
    return f"{customer_id_prefix}-session-{session_id}{country_and_rest_suffix}"

# ===========================
# Image Preprocessing for Captcha
# ===========================


def preprocess_image(image_path):
    try:
        print(f"   - Preprocessing image: {image_path}")
        img = Image.open(image_path).convert('L')  # grayscale
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(2)  # increase contrast
        img = img.point(lambda x: 0 if x < 140 else 255)  # binarize
        processed_path = image_path.replace(".png", "_processed.png")
        img.save(processed_path)
        return processed_path
    except Exception as e:
        print(f"   - ⚠️ Image processing failed: {e}")
        return image_path

# ===========================
# Solve Captcha
# ===========================


def solve_captcha_automatically(captcha_path):
    print("🤖 Solving CAPTCHA with Capsolver...")
    processed_path = preprocess_image(captcha_path)
    solution = extract_text_from_image(processed_path)
    if solution:
        print(f"   ✅ Captcha solved: '{solution}'")
        return solution
    print("   ❌ Captcha OCR failed.")
    return None

# ===========================
# Save Links
# ===========================


def save_links_to_json(links_data, output_folder, year, village):
    os.makedirs(output_folder, exist_ok=True)
    filename = f"document_links_{village}_{year}.json"
    filepath = os.path.join(output_folder, filename)
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(links_data, f, ensure_ascii=False, indent=2)
    print(f"   💾 Saved {len(links_data)} document links to: {filepath}")
    return filepath

# ===========================
# Screenshot Function Removed
# ===========================
# Screenshots are now handled by fourbrowsers_pubsub.py
# This function has been removed to focus only on URL extraction

# ===========================
# Main Function
# ===========================


def test_login_page(year, district, taluka, village, article_type, output_folder, mongo_collection, publisher=None, topic_path=None):
    """
    Main function with comprehensive retry logic for Playwright errors
    """

    for retry_attempt in range(MAX_RETRIES):
        try:
            print(
                f"\n🔄 Attempt {retry_attempt + 1}/{MAX_RETRIES} for year {year}")

            if retry_attempt > 0:
                print(f"⏳ Waiting {RETRY_DELAY} seconds before retry...")
                time.sleep(RETRY_DELAY)

            # Try to extract links
            success = attempt_link_extraction(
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


def attempt_link_extraction(year, district, taluka, village, article_type, output_folder, mongo_collection, publisher=None, topic_path=None):
    """
    Single attempt at link extraction with error handling
    """
    dynamic_username = generate_dynamic_proxy_username(
        BASE_THORDATA_PROXY_USERNAME)

    with sync_playwright() as p:
        browser = None
        try:
            # Proxy
            proxy_config = {
                "server": SMART_PROXY_SERVER,
                "username": BASE_SMART_PROXY_USERNAME,
                "password": SMART_PROXY_PASSWORD
            }

            os.makedirs(output_folder, exist_ok=True)

            # Launch browser
            browser = p.chromium.launch(
                headless=False, slow_mo=500, proxy=proxy_config)
            context = browser.new_context(
                ignore_https_errors=True, accept_downloads=True)
            page = context.new_page()
            page.set_default_timeout(90000)

            print(f"   🌐 Browser launched successfully for year {year}")

            # Navigate to target URL with retry
            if not navigate_to_target(page):
                print(f"   ❌ Navigation failed for year {year}")
                return False

            # Solve CAPTCHA with retry
            if not solve_captcha_with_retry(page):
                print(f"   ❌ CAPTCHA solving failed for year {year}")
                return False

            # Extract links
            links_data = extract_links_from_page(page)

            if not links_data:
                print(f"   ❌ No download links found for year {year}")
                return False

            # Save links
            save_links_data(links_data, year, article_type,
                            village, taluka, mongo_collection, output_folder, publisher, topic_path)

            print(
                f"   ✅ Successfully extracted and saved {len(links_data)} links for year {year}")
            return True

        except PlaywrightError as e:
            print(f"   ❌ Playwright error for year {year}: {e}")
            print(f"   🔄 This attempt failed, will retry...")
            return False
        except Exception as e:
            print(f"   ❌ Unexpected error for year {year}: {e}")
            print(f"   🔄 This attempt failed, will retry...")
            return False
        finally:
            if browser:
                try:
                    browser.close()
                    print(f"   🔒 Browser closed for year {year}")
                except Exception:
                    pass


def navigate_to_target(page):
    """Navigate to target URL with error handling"""
    try:
        print("🌐 Navigating to target URL...")
        page.goto(TARGET_URL, wait_until="domcontentloaded")
        print("✅ Successfully navigated to target URL")
        return True
    except Exception as e:
        print(f"❌ Failed to navigate to target URL: {e}")
        return False


def solve_captcha_with_retry(page):
    """Solve CAPTCHA with simple retry logic"""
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
            captcha_img_locator.wait_for(state="visible", timeout=30000)
            captcha_img_locator.screenshot(path=captcha_path)

            # Solve CAPTCHA
            captcha_text = solve_captcha_automatically(captcha_path)
            if not captcha_text:
                continue

            # Fill form and submit
            page.locator("//input[@id='cpatchaTextBox']").fill(captcha_text)
            page.select_option("#dbselect", year)
            page.select_option("#district_id", district)
            page.select_option("#taluka_id", taluka)
            page.select_option("#village_id", village)
            page.select_option("#article_id", article_type)
            page.locator("//input[@id='free_text']").fill(year)
            page.locator("//button[@id='submit']").click()
            time.sleep(5)

            # Check for CAPTCHA error
            if error_message_locator.is_visible():
                print("⚠️ Invalid CAPTCHA. Retrying...")
                page.reload()
            else:
                print("✅ CAPTCHA solved successfully!")
                return True

        except PlaywrightTimeoutError:
            print("❌ CAPTCHA image timeout. Retrying...")
            continue
        except Exception as e:
            print(f"❌ CAPTCHA error: {e}. Retrying...")
            continue

    print(f"❌ Failed to solve CAPTCHA after {MAX_CAPTCHA_ATTEMPTS} attempts")
    return False


def extract_links_from_page(page):
    """Extract download links from the page"""
    try:
        print("🔍 Extracting download links...")

        # Configure results display
        page.select_option("//select[@class='dt-input']", "All")
        page.wait_for_load_state('networkidle', timeout=30000)
        page.locator("#tableparty").wait_for(state="visible", timeout=30000)

        # Get download links
        download_links = page.locator("#tableparty a.btn.btn-info").all()

        if not download_links:
            print("❌ No download links found.")
            return []

        print(f"✅ Found {len(download_links)} download links.")
        links_data = []

        for i, link_locator in enumerate(download_links):
            try:
                relative_url = link_locator.get_attribute('href')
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


def save_links_data(links_data, year, article_type, village, taluka, mongo_collection, output_folder, publisher=None, topic_path=None):
    """Save extracted links to JSON, MongoDB, and Pub/Sub simultaneously"""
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
# Run
# ===========================
if __name__ == "__main__":
    VILLAGE_NAME = "वरळी"
    TALUKA_NAME = "मुंबई"
    DISTRICT_NAME = "मुंबई"
    START_YEAR = 2019  # Define start year
    END_YEAR = 2023    # Define end year
    ARTICLE_TYPE = "करारनामा"
    # <-- change this name as you like
    BASE_OUTPUT_FOLDER = "links_only"

    # Setup Pub/Sub
    print("🔧 Setting up Google Cloud Pub/Sub...")
    publisher, topic_path = setup_pubsub()
    if publisher is None:
        print("❌ Failed to setup Pub/Sub. Exiting...")
        exit(1)
    print("✅ Pub/Sub setup completed")

    # Connect to MongoDB
    mongo_collection = connect_to_mongodb()

    if mongo_collection is None:
        print("❌ Failed to connect to MongoDB. Exiting...")
        exit(1)

    print(f"\n🚀 Starting automated processing from {START_YEAR} to {END_YEAR}")
    print(
        f"📍 Village: {VILLAGE_NAME}, Taluka: {TALUKA_NAME}, District: {DISTRICT_NAME}")
    print(f"📄 Article Type: {ARTICLE_TYPE}")
    print("=" * 80)

    for year in range(START_YEAR, END_YEAR + 1):
        print(
            f"\n=== 📅 Processing Year: {year} for Village: {VILLAGE_NAME} ===")
        village_slug = VILLAGE_NAME.replace(" ", "_")
        # For links
        download_folder = os.path.join(
            BASE_OUTPUT_FOLDER, "links", village_slug, str(year))

        # Screenshots are now handled by fourbrowsers_pubsub.py
        # No screenshot folder needed here

        try:
            success = test_login_page(
                year=str(year),
                district=DISTRICT_NAME,
                taluka=TALUKA_NAME,
                village=VILLAGE_NAME,
                article_type=ARTICLE_TYPE,
                output_folder=download_folder,
                mongo_collection=mongo_collection,
                publisher=publisher,
                topic_path=topic_path
            )

            if success:
                print(f"✅ Completed processing for year {year}")
            else:
                print(f"⚠️ Failed to process year {year} after all retries")
                print("⏭️ Continuing to next year...")
                continue

            # Add a delay between years to avoid overwhelming the server
            if year < END_YEAR:
                print(f"⏳ Waiting 10 seconds before processing next year...")
                time.sleep(10)

        except Exception as e:
            print(f"❌ Unexpected error processing year {year}: {e}")
            print("⏭️ Continuing to next year...")
            continue

    print(
        f"\n🎉 Completed processing all years from {START_YEAR} to {END_YEAR}")
    print("💾 All URLs have been saved to both JSON files and MongoDB")
    print("📸 Screenshots will be taken by fourbrowsers_pubsub.py when consuming from Pub/Sub")
