import time
import random
import string
import os
import uuid
import json
from datetime import datetime
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError, Error as PlaywrightError
from PIL import Image, ImageEnhance
from pymongo import MongoClient

from captcha_solver import extract_text_from_image

# MongoDB setup
MONGODB_URI = os.getenv("MONGODB_URI", "mongodb+srv://varshinir:6xTu4HjqF010zk3D@realm.bkeia.mongodb.net/test?retryWrites=true&w=majority")
client = MongoClient(MONGODB_URI)
db = client["test"]
collection = db["Urls"]

# Proxy credentials
BASE_THORDATA_PROXY_USERNAME = "td-customer-hdXMhtuot8ni-country-in-state-maharashtra"
THORDATA_PROXY_PASSWORD = "iyHxHphyuy3i"
THORDATA_PROXY_SERVER = "42q6t9rp.as.thordata.net:9999"

BASE_SMART_PROXY_USERNAME = "verificationuser"
SMART_PROXY_PASSWORD = "dJfA1cdMOpb60v5rau"
SMART_PROXY_SERVER = "gate.decodo.com:7000"

TARGET_URL = "https://pay2igr.igrmaharashtra.gov.in/eDisplay/Propertydetails/index"

# 📁 Base directory for organizing files
BASE_DATA_DIR = "scraped_data"

# 🔧 Generate rotating proxy username with session ID
def generate_dynamic_proxy_username(base_username):
    if '-country-' in base_username:
        parts = base_username.split('-country-', 1)
        customer_id_prefix = parts[0]
        country_and_rest_suffix = '-country-' + parts[1]
    else:
        customer_id_prefix = base_username
        country_and_rest_suffix = ""
    session_id = ''.join(random.choices(string.ascii_lowercase + string.digits, k=8))
    return f"{customer_id_prefix}-session-{session_id}{country_and_rest_suffix}"

# 📁 Create folder structure and return folder path
def create_folder_structure(year, district, taluka, village, article_type):
    """
    Create organized folder structure: BASE_DIR/village/year/district/taluka/document_type/
    Returns the full folder path
    """
    # Sanitize folder names (remove special characters that might cause issues)
    def sanitize_folder_name(name):
        # Replace common problematic characters
        replacements = {
            ' ': '_',
            '/': '_',
            '\\': '_',
            ':': '_',
            '*': '_',
            '?': '_',
            '"': '_',
            '<': '_',
            '>': '_',
            '|': '_'
        }
        sanitized = str(name)
        for old, new in replacements.items():
            sanitized = sanitized.replace(old, new)
        return sanitized
    
    # Create folder path with village as main folder
    folder_path = Path(BASE_DATA_DIR) / sanitize_folder_name(village) / sanitize_folder_name(year) / sanitize_folder_name(district) / sanitize_folder_name(taluka) / sanitize_folder_name(article_type)
    
    # Create directories if they don't exist
    folder_path.mkdir(parents=True, exist_ok=True)
    
    print(f"📁 Created folder structure: {folder_path}")
    return str(folder_path)

# 💾 Save URLs to local files and MongoDB
def save_urls_to_local_and_mongodb(urls, year, district, taluka, village, article_type):
    """Save URLs to both local files and MongoDB with job IDs and folder paths"""
    if not urls:
        print("❌ No URLs to save")
        return []
    
    # Create folder structure
    folder_path = create_folder_structure(year, district, taluka, village, article_type)
    
    saved_records = []
    
    # Save URLs to local JSON file
    urls_file_path = Path(folder_path) / f"urls_{year}_{article_type}.json"
    local_data = {
        "metadata": {
            "year": year,
            "district": district,
            "taluka": taluka,
            "village": village,
            "article_type": article_type,
            "total_urls": len(urls),
            "created_at": datetime.utcnow().isoformat(),
            "folder_path": folder_path
        },
        "urls": []
    }
    
    for i, url in enumerate(urls, 1):
        # Generate unique job ID
        job_id = str(uuid.uuid4())
        
        # Prepare URL data for local file
        url_data = {
            "job_id": job_id,
            "url": url,
            "index": i,
            "status": "url_fetched"
        }
        local_data["urls"].append(url_data)
        
        # Create document for MongoDB
        document = {
            "job_id": job_id,
            "url": url,
            "status": "url_fetched",
            "year": year,
            "district": district,
            "taluka": taluka,
            "village": village,
            "article_type": article_type,
            "folder_path": folder_path,  # New field for folder structure
            "local_file_path": str(urls_file_path),  # Path to local JSON file
            "url_index": i,
            "created_at": datetime.utcnow(),
            "updated_at": datetime.utcnow()
        }
        
        try:
            # Insert into MongoDB
            result = collection.insert_one(document)
            saved_records.append({
                "job_id": job_id,
                "url": url,
                "mongo_id": str(result.inserted_id),
                "folder_path": folder_path,
                "local_file_path": str(urls_file_path)
            })
            print(f"   💾 Saved Job ID: {job_id} to MongoDB and local structure")
            
        except Exception as e:
            print(f"   ❌ Error saving Job ID {job_id} to MongoDB: {e}")
    
    # Save to local JSON file
    try:
        with open(urls_file_path, 'w', encoding='utf-8') as f:
            json.dump(local_data, f, indent=2, ensure_ascii=False)
        print(f"📄 Saved {len(urls)} URLs to local file: {urls_file_path}")
    except Exception as e:
        print(f"❌ Error saving to local file: {e}")
    
    print(f"✅ Saved {len(saved_records)} URLs to both MongoDB and local structure")
    return saved_records

# 🧼 Preprocess CAPTCHA image for better OCR
def preprocess_image(image_path):
    try:
        print(f"   - Preprocessing image: {image_path}")
        img = Image.open(image_path).convert('L')  # Convert to grayscale
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(2)  # Increase contrast
        img = img.point(lambda x: 0 if x < 140 else 255)  # Binarize
        processed_path = image_path.replace(".png", "_processed.png")
        img.save(processed_path)
        return processed_path
    except Exception as e:
        print(f"   - ⚠️ Image processing failed: {e}")
        return image_path

# 🧠 Solve CAPTCHA using OCR
def solve_captcha_automatically(captcha_path):
    print("🤖 Solving CAPTCHA with Capsolver...")
    processed_path = preprocess_image(captcha_path)
    solution = extract_text_from_image(processed_path)
    if solution:
        print(f"   ✅ Capsolver result: '{solution}'")
        return solution
    print("   ❌ Capsolver method failed.")
    return None

# 🎯 Main function for URL extraction from search results with retry logic
def extract_search_result_urls_with_retry(year, district, taluka, village, article_type, max_retries=1):
    """Extract URLs with retry logic for robustness"""
    
    for attempt in range(max_retries + 1):
        if attempt > 0:
            print(f"\n🔄 RETRY ATTEMPT {attempt} for Year {year}")
            time.sleep(5)  # Wait before retry
        
        try:
            return extract_search_result_urls(year, district, taluka, village, article_type)
        except Exception as e:
            print(f"❌ Error on attempt {attempt + 1} for year {year}: {e}")
            if attempt == max_retries:
                print(f"❌ Failed after {max_retries + 1} attempts for year {year}. Moving to next year.")
                return []
            else:
                print(f"🔄 Will retry year {year} in 5 seconds...")
    
    return []

# 🎯 Core function for URL extraction from search results
def extract_search_result_urls(year, district, taluka, village, article_type):
    dynamic_username = generate_dynamic_proxy_username(BASE_THORDATA_PROXY_USERNAME)
    collected_urls = []

    with sync_playwright() as p:
        browser = None
        try:
            # 🔌 Configure proxy (using SmartProxy in this example)
            proxy_config = {
                "server": SMART_PROXY_SERVER,
                "username": BASE_SMART_PROXY_USERNAME,
                "password": SMART_PROXY_PASSWORD
            }

            # 🧭 Launch browser
            browser = p.chromium.launch(headless=False, slow_mo=500, proxy=proxy_config)
            context = browser.new_context(ignore_https_errors=True)
            page = context.new_page()
            page.set_default_timeout(90000)
            page.goto(TARGET_URL, wait_until="domcontentloaded")

            captcha_img_locator = page.locator("#captcha-img")
            captcha_path = os.path.join('captcha_new.png')
            error_message_locator = page.locator(".message.error:has-text('Invalid CAPTCHA code. Please match exact case.')")

            attempt_count = 0
            # 🔁 Try solving CAPTCHA until correct
            while True:
                attempt_count += 1
                print(f"\n--- Attempt {attempt_count} to solve CAPTCHA and fill form ---")
                try:
                    captcha_img_locator.wait_for(state="visible", timeout=30000)
                    captcha_img_locator.screenshot(path=captcha_path)
                except PlaywrightTimeoutError:
                    print("❌ CAPTCHA image not visible within timeout. Retrying...")
                    continue

                captcha_text = solve_captcha_automatically(captcha_path)
                if not captcha_text:
                    continue

                # 📥 Fill form with search parameters
                print(f"   📝 Filling form: Year={year}, District={district}, Taluka={taluka}, Village={village}, Type={article_type}")
                page.locator("//input[@id='cpatchaTextBox']").fill(captcha_text)
                page.select_option("#dbselect", year)
                page.select_option("#district_id", district)
                page.select_option("#taluka_id", taluka)
                page.select_option("#village_id", village)
                page.select_option("#article_id", article_type)
                page.locator("//input[@id='free_text']").fill(year)
                page.locator("//button[@id='submit']").click()
                time.sleep(5)

                if error_message_locator.is_visible():
                    print("⚠️ Invalid CAPTCHA error detected. Retrying...")
                    page.reload()
                else:
                    print("✅ Form submitted successfully!")
                    break

            # 📄 Wait for search results and extract URLs
            print("🔍 Waiting for search results...")
            page.select_option("//select[@class='dt-input']", "All")
            page.wait_for_load_state('networkidle', timeout=30000)
            page.locator("#tableparty").wait_for(state="visible", timeout=30000)
            
            # 🔗 Find all links in the search results table
            search_result_links = page.locator("#tableparty a").all()

            if not search_result_links:
                print("❌ No links found in search results.")
            else:
                print(f"✅ Found {len(search_result_links)} links in search results.")

                # 🔗 Extract all URLs from search results
                for i, link_locator in enumerate(search_result_links):
                    try:
                        href = link_locator.get_attribute('href')
                        if href:
                            # Handle relative URLs
                            if href.startswith('/'):
                                full_url = f"https://pay2igr.igrmaharashtra.gov.in{href}"
                            elif href.startswith('http'):
                                full_url = href
                            else:
                                full_url = f"https://pay2igr.igrmaharashtra.gov.in/{href}"
                            
                            collected_urls.append(full_url)
                            print(f"   🔗 URL {i+1}: {full_url}")
                        else:
                            print(f"   ⚠️ No href found for link {i+1}")
                    except Exception as e:
                        print(f"   ❌ Error extracting URL from link {i+1}: {e}")

                print(f"✅ Collected {len(collected_urls)} URLs for: Year={year}, Village={village}")
                
                # 💾 Save URLs to both local structure and MongoDB
                if collected_urls:
                    saved_records = save_urls_to_local_and_mongodb(
                        collected_urls, year, district, taluka, village, article_type
                    )

        except PlaywrightError as e:
            print(f"❌ Playwright error: {e}")
        except Exception as e:
            print(f"❌ Unexpected error: {e}")
        finally:
            if browser:
                browser.close()
    
    return collected_urls

# 📊 Get summary of all saved records
def get_mongodb_summary():
    """Get summary of all records in MongoDB"""
    try:
        total_count = collection.count_documents({})
        status_counts = list(collection.aggregate([
            {"$group": {"_id": "$status", "count": {"$sum": 1}}}
        ]))
        
        year_counts = list(collection.aggregate([
            {"$group": {"_id": "$year", "count": {"$sum": 1}}},
            {"$sort": {"_id": 1}}
        ]))
        
        village_counts = list(collection.aggregate([
            {"$group": {"_id": "$village", "count": {"$sum": 1}}}
        ]))
        
        print(f"\n📊 MongoDB Summary:")
        print(f"   Total records: {total_count}")
        
        print(f"\n   By Status:")
        for status_info in status_counts:
            print(f"   - {status_info['_id']}: {status_info['count']}")
            
        print(f"\n   By Year:")
        for year_info in year_counts:
            print(f"   - {year_info['_id']}: {year_info['count']}")
            
        print(f"\n   By Village:")
        for village_info in village_counts:
            print(f"   - {village_info['_id']}: {village_info['count']}")
            
        return total_count, status_counts
    except Exception as e:
        print(f"❌ Error getting MongoDB summary: {e}")
        return 0, []

# 📁 Create overall summary of local folder structure
def create_overall_summary():
    """Create an overall summary of the folder structure and data"""
    summary_file = Path(BASE_DATA_DIR) / "OVERALL_SUMMARY.txt"
    
    try:
        with open(summary_file, 'w', encoding='utf-8') as f:
            f.write("OVERALL SCRAPING SUMMARY\n")
            f.write("========================\n")
            f.write(f"Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            
            f.write("FOLDER STRUCTURE:\n")
            f.write(f"Base Directory: {BASE_DATA_DIR}/\n")
            f.write("Structure: village/year/district/taluka/document_type/\n\n")
            
            # Walk through the directory structure
            if Path(BASE_DATA_DIR).exists():
                f.write("CREATED FOLDERS:\n")
                for root, dirs, files in os.walk(BASE_DATA_DIR):
                    level = root.replace(BASE_DATA_DIR, '').count(os.sep)
                    indent = '  ' * level
                    f.write(f"{indent}{os.path.basename(root)}/\n")
                    subindent = '  ' * (level + 1)
                    for file in files:
                        if file != "OVERALL_SUMMARY.txt":
                            f.write(f"{subindent}{file}\n")
            
            # Add MongoDB summary
            total_count, status_counts = get_mongodb_summary()
            f.write(f"\nMONGODB SUMMARY:\n")
            f.write(f"Total records: {total_count}\n")
            for status_info in status_counts:
                f.write(f"{status_info['_id']}: {status_info['count']}\n")
        
        print(f"📋 Created overall summary: {summary_file}")
        
    except Exception as e:
        print(f"❌ Error creating overall summary: {e}")

# 📅 Entry point
if __name__ == "__main__":
    VILLAGE_NAME = "एक्सर"
    TALUKA_NAME = "मुंबई"
    DISTRICT_NAME = "मुंबई"
    START_YEAR = 2019
    END_YEAR = 2025
    ARTICLE_TYPE = "सेल डीड"

    print(f"📁 Data will be organized in: {BASE_DATA_DIR}/")
    print(f"📁 Folder structure: village/year/district/taluka/document_type/")
    
    all_urls = []
    all_records = []
    
    for year in range(START_YEAR, END_YEAR + 1):
        print(f"\n=== 📅 Processing Year: {year} for Village: {VILLAGE_NAME} ===")

        urls = extract_search_result_urls_with_retry(
            year=str(year),
            district=DISTRICT_NAME,
            taluka=TALUKA_NAME,
            village=VILLAGE_NAME,
            article_type=ARTICLE_TYPE
        )
        
        all_urls.extend(urls)
    
    # 📊 Show final summary and create overall summary file
    if all_urls:
        print(f"\n🎉 COMPLETE! Total URLs collected: {len(all_urls)}")
        create_overall_summary()
        get_mongodb_summary()
    else:
        print("\n❌ No URLs were collected across any years.")
        create_overall_summary()  # Still create summary even if no data