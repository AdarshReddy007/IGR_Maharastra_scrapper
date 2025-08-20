import time
import random
import string
import os
import json
import threading
from datetime import datetime
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError, Error as PlaywrightError
from PIL import Image, ImageEnhance
from typing import Dict, List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
import math

from captcha_solver import extract_text_from_image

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
# Error Types for Tracking
# ===========================
class ErrorTypes:
    TIMEOUT_ERROR = "TimeoutError"
    CAPTCHA_ERROR = "CaptchaError"
    NETWORK_ERROR = "NetworkError"
    PARSING_ERROR = "ParsingError"
    ELEMENT_NOT_FOUND = "ElementNotFoundError"
    UNKNOWN_ERROR = "UnknownError"

# ===========================
# Thread-safe Global Results List
# ===========================
SCRAPED_RECORDS = []
RESULTS_LOCK = threading.Lock()

# ===========================
# Logging Functions (Thread-safe)
# ===========================
def log_message(message, log_file="process_log.txt", browser_id=None):
    """Thread-safe enhanced logging function with timestamps and browser ID"""
    if browser_id is not None:
        formatted_message = f"[Browser-{browser_id}] {message}"
    else:
        formatted_message = message
    
    print(formatted_message)
    with open(log_file, "a", encoding="utf-8") as f:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        f.write(f"[{timestamp}] {formatted_message}\n")

def log_error(record_id: str, error_type: str, error_details: str, log_file: str, browser_id=None):
    """Thread-safe dedicated error logging function"""
    error_msg = f"❌ Record {record_id}: {error_type} - {error_details}"
    log_message(error_msg, log_file, browser_id)

# ===========================
# Proxy Username Rotation
# ===========================
def generate_dynamic_proxy_username(base_username, browser_id):
    """Generate dynamic proxy username for session rotation with browser ID"""
    if '-country-' in base_username:
        parts = base_username.split('-country-', 1)
        customer_id_prefix = parts[0]
        country_and_rest_suffix = '-country-' + parts[1]
    else:
        customer_id_prefix = base_username
        country_and_rest_suffix = ""
    
    session_id = ''.join(random.choices(string.ascii_lowercase + string.digits, k=8))
    return f"{customer_id_prefix}-browser{browser_id}-session-{session_id}{country_and_rest_suffix}"

# ===========================
# Image Preprocessing for Captcha
# ===========================
def preprocess_image(image_path, browser_id=None):
    """Preprocess captcha image for better OCR accuracy"""
    try:
        log_message(f"   - Preprocessing image: {image_path}", browser_id=browser_id)
        img = Image.open(image_path).convert('L')  # Convert to grayscale
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(2)  # Increase contrast
        img = img.point(lambda x: 0 if x < 140 else 255)  # Binarize image
        processed_path = image_path.replace(".png", "_processed.png")
        img.save(processed_path)
        return processed_path
    except Exception as e:
        log_message(f"   - ⚠️ Image processing failed: {e}", browser_id=browser_id)
        return image_path

# ===========================
# Solve Captcha
# ===========================
def solve_captcha_automatically(captcha_path, browser_id=None):
    """Solve CAPTCHA using OCR with preprocessing"""
    log_message("🤖 Solving CAPTCHA with Capsolver...", browser_id=browser_id)
    processed_path = preprocess_image(captcha_path, browser_id)
    solution = extract_text_from_image(processed_path)
    if solution:
        log_message(f"   ✅ Captcha solved: '{solution}'", browser_id=browser_id)
        return solution
    log_message("   ❌ Captcha OCR failed.", browser_id=browser_id)
    return None

# ===========================
# Extract Record Details from Table
# ===========================
def extract_table_records(page, log_file: str, browser_id=None) -> List[Dict]:
    """
    Extract detailed record information from the results table
    Returns a list of dictionaries containing all available record details
    """
    records = []
    try:
        log_message("🔍 Extracting record details from table...", log_file, browser_id)
        
        # Wait for table to be visible
        page.wait_for_selector("#tableparty", timeout=30000)
        
        # Get all table rows (excluding header)
        rows = page.locator("#tableparty tbody tr").all()
        log_message(f"   Found {len(rows)} table rows", log_file, browser_id)
        
        for i, row in enumerate(rows, 1):
            try:
                record = {
                    'record_id': f"record_{i}",
                    'status': 'success',
                    'error_kind': '',
                    'timestamp': datetime.now().isoformat(),
                    'scraped_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    'browser_id': browser_id
                }
                
                # Extract data from each column
                cells = row.locator("td").all()
                
                if len(cells) >= 6:  # Assuming minimum 6 columns
                    record.update({
                        'sr_no': cells[0].inner_text().strip() if len(cells) > 0 else '',
                        'party_name': cells[1].inner_text().strip() if len(cells) > 1 else '',
                        'document_type': cells[2].inner_text().strip() if len(cells) > 2 else '',
                        'registration_date': cells[3].inner_text().strip() if len(cells) > 3 else '',
                        'document_number': cells[4].inner_text().strip() if len(cells) > 4 else '',
                        'consideration_amount': cells[5].inner_text().strip() if len(cells) > 5 else '',
                    })
                    
                    # Extract additional columns if they exist
                    if len(cells) > 6:
                        record['property_description'] = cells[6].inner_text().strip()
                    if len(cells) > 7:
                        record['location'] = cells[7].inner_text().strip()
                    if len(cells) > 8:
                        record['area'] = cells[8].inner_text().strip()
                    
                    # Extract document link if available
                    link_element = row.locator("a.btn.btn-info")
                    if link_element.count() > 0:
                        relative_url = link_element.get_attribute('href')
                        if relative_url:
                            if relative_url.startswith('/'):
                                document_url = f"https://pay2igr.igrmaharashtra.gov.in{relative_url}"
                            elif relative_url.startswith('http'):
                                document_url = relative_url
                            else:
                                document_url = f"https://pay2igr.igrmaharashtra.gov.in/{relative_url}"
                            record['document_url'] = document_url
                        else:
                            record['document_url'] = ''
                    else:
                        record['document_url'] = ''
                        
                else:
                    log_message(f"   ⚠️ Row {i} has insufficient columns: {len(cells)}", log_file, browser_id)
                    record.update({
                        'status': 'failed',
                        'error_kind': ErrorTypes.PARSING_ERROR,
                        'error_details': f'Insufficient columns: {len(cells)}',
                        'raw_text': ' | '.join([cell.inner_text().strip() for cell in cells])
                    })
                
                records.append(record)
                log_message(f"   ✅ Extracted record {i}: {record.get('party_name', 'N/A')}", log_file, browser_id)
                
            except Exception as e:
                error_record = {
                    'record_id': f"record_{i}",
                    'status': 'failed',
                    'error_kind': ErrorTypes.PARSING_ERROR,
                    'error_details': str(e),
                    'timestamp': datetime.now().isoformat(),
                    'scraped_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    'browser_id': browser_id
                }
                records.append(error_record)
                log_error(f"record_{i}", ErrorTypes.PARSING_ERROR, str(e), log_file, browser_id)
        
        log_message(f"✅ Successfully extracted {len([r for r in records if r['status'] == 'success'])} records", log_file, browser_id)
        return records
        
    except Exception as e:
        log_error("table_extraction", ErrorTypes.PARSING_ERROR, str(e), log_file, browser_id)
        return [{
            'record_id': 'extraction_failed',
            'status': 'failed',
            'error_kind': ErrorTypes.PARSING_ERROR,
            'error_details': str(e),
            'timestamp': datetime.now().isoformat(),
            'scraped_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            'browser_id': browser_id
        }]

# ===========================
# Enhanced Record Scraping with Screenshot
# ===========================
def scrape_record_with_screenshot(context, record: Dict, screenshot_folder: str, log_file: str, browser_id: int, max_retries: int = 3) -> Dict:
    """
    Scrape individual record with screenshot capture and enhanced error handling
    Updates the record in-place with success/failure status
    """
    record_id = record.get('record_id', 'unknown')
    document_url = record.get('document_url', '')
    
    if not document_url:
        record.update({
            'status': 'failed',
            'error_kind': ErrorTypes.ELEMENT_NOT_FOUND,
            'error_details': 'No document URL found',
            'screenshot_status': 'skipped'
        })
        return record
    
    for attempt in range(1, max_retries + 1):
        page = None
        try:
            log_message(f"📸 Scraping {record_id} (Attempt {attempt}/{max_retries}): {document_url}", log_file, browser_id)
            
            page = context.new_page()
            page.set_default_timeout(60000)
            page.set_viewport_size({"width": 1920, "height": 1080})
            page.emulate_media(media="screen")
            
            # Navigate to document URL
            page.goto(document_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_load_state("load")
            time.sleep(8)  # Wait for dynamic content
            
            # Take screenshot of first page
            first_ss_path = os.path.join(screenshot_folder, f"browser{browser_id}_{record_id}_page1.png")
            page.screenshot(path=first_ss_path, full_page=True)
            record['screenshot_page1'] = first_ss_path
            log_message(f"   ✅ Page 1 screenshot saved: {first_ss_path}", log_file, browser_id)
            
            # Try to capture second page if available
            next_button = page.locator("text=Next")
            if next_button.is_visible():
                try:
                    next_button.click()
                    page.wait_for_load_state("load")
                    time.sleep(3)
                    second_ss_path = os.path.join(screenshot_folder, f"browser{browser_id}_{record_id}_page2.png")
                    page.screenshot(path=second_ss_path, full_page=True)
                    record['screenshot_page2'] = second_ss_path
                    log_message(f"   ✅ Page 2 screenshot saved: {second_ss_path}", log_file, browser_id)
                except Exception as e:
                    log_message(f"   ⚠️ Could not capture second page: {e}", log_file, browser_id)
                    record['screenshot_page2'] = 'failed'
            else:
                record['screenshot_page2'] = 'not_available'
            
            # Extract additional document details if available on the page
            try:
                document_details = extract_document_page_details(page)
                record.update(document_details)
            except Exception as e:
                log_message(f"   ⚠️ Could not extract additional document details: {e}", log_file, browser_id)
                record['additional_details_error'] = str(e)
            
            # Mark as successful
            record.update({
                'status': 'success',
                'error_kind': '',
                'screenshot_status': 'completed',
                'scrape_timestamp': datetime.now().isoformat()
            })
            
            log_message(f"   ✅ Successfully scraped {record_id}", log_file, browser_id)
            return record
            
        except PlaywrightTimeoutError as e:
            error_type = ErrorTypes.TIMEOUT_ERROR
            error_details = f"Timeout on attempt {attempt}: {str(e)}"
            log_error(record_id, error_type, error_details, log_file, browser_id)
            
            if attempt == max_retries:
                record.update({
                    'status': 'failed',
                    'error_kind': error_type,
                    'error_details': error_details,
                    'screenshot_status': 'failed_timeout'
                })
            else:
                time.sleep(7)  # Wait before retry
                
        except Exception as e:
            error_type = ErrorTypes.UNKNOWN_ERROR
            error_details = f"Error on attempt {attempt}: {str(e)}"
            log_error(record_id, error_type, error_details, log_file, browser_id)
            
            if attempt == max_retries:
                record.update({
                    'status': 'failed',
                    'error_kind': error_type,
                    'error_details': error_details,
                    'screenshot_status': 'failed_error'
                })
            else:
                time.sleep(7)  # Wait before retry
                
        finally:
            if page:
                try:
                    page.close()
                except Exception:
                    pass
    
    return record

# ===========================
# Extract Additional Document Details
# ===========================
def extract_document_page_details(page) -> Dict:
    """
    Extract additional details from the document detail page
    """
    details = {}
    try:
        # Extract document-specific information
        if page.locator("h1, .document-title").count() > 0:
            details['document_title'] = page.locator("h1, .document-title").first.inner_text().strip()
        
        if page.locator(".registration-office, .office-name").count() > 0:
            details['registration_office'] = page.locator(".registration-office, .office-name").first.inner_text().strip()
        
        if page.locator(".stamp-duty, .duty-amount").count() > 0:
            details['stamp_duty'] = page.locator(".stamp-duty, .duty-amount").first.inner_text().strip()
        
        # Extract table data if present
        if page.locator("table").count() > 0:
            table_data = []
            rows = page.locator("table tr").all()
            for row in rows[:10]:  # Limit to first 10 rows to avoid excessive data
                cells = row.locator("td").all()
                if len(cells) >= 2:
                    row_data = [cell.inner_text().strip() for cell in cells[:5]]  # Limit columns
                    table_data.append(row_data)
            if table_data:
                details['additional_table_data'] = table_data
            
    except Exception as e:
        details['extraction_error'] = str(e)
    
    return details

# ===========================
# Divide Records into Parts
# ===========================
def divide_records_into_parts(records: List[Dict], num_parts: int = 4) -> List[List[Dict]]:
    """
    Divide records into specified number of parts for parallel processing
    """
    if not records or len(records) == 0:
        return [[] for _ in range(num_parts)]
    
    part_size = math.ceil(len(records) / num_parts)
    parts = []
    
    for i in range(num_parts):
        start_idx = i * part_size
        end_idx = min(start_idx + part_size, len(records))
        part = records[start_idx:end_idx]
        parts.append(part)
        
        # Log the division
        if part:
            print(f"📊 Part {i+1}: Records {start_idx+1}-{end_idx} ({len(part)} records)")
    
    return parts

# ===========================
# Browser Worker Function
# ===========================
def process_records_with_browser(browser_id: int, records_part: List[Dict], year: str, district: str, 
                                taluka: str, village: str, article_type: str, output_folder: str, 
                                screenshot_folder: str, log_file: str) -> List[Dict]:
    """
    Process a part of records using a dedicated browser instance
    """
    if not records_part:
        log_message(f"🚫 No records assigned to browser {browser_id}", log_file, browser_id)
        return []
    
    log_message(f"🚀 Starting browser {browser_id} with {len(records_part)} records", log_file, browser_id)
    
    # Generate unique proxy username for this browser
    dynamic_username = generate_dynamic_proxy_username(BASE_THORDATA_PROXY_USERNAME, browser_id)
    
    processed_records = []
    
    with sync_playwright() as p:
        browser = None
        try:
            # Configure proxy for this browser
            proxy_config = {
                "server": SMART_PROXY_SERVER,
                "username": BASE_SMART_PROXY_USERNAME,
                "password": SMART_PROXY_PASSWORD
            }

            browser = p.chromium.launch(
                headless=False, 
                slow_mo=300,  # Slightly faster than single browser
                proxy=proxy_config
            )
            context = browser.new_context(ignore_https_errors=True, accept_downloads=True)
            
            log_message(f"✅ Browser {browser_id} launched successfully", log_file, browser_id)
            
            # Process each record in this part
            for i, record in enumerate(records_part, 1):
                if record.get('document_url'):  # Only process records with URLs
                    log_message(f"--- Processing Record {i}/{len(records_part)} (ID: {record.get('record_id')}) ---", log_file, browser_id)
                    
                    # Scrape record with screenshots and additional details
                    updated_record = scrape_record_with_screenshot(
                        context, record, screenshot_folder, log_file, browser_id
                    )
                    
                    processed_records.append(updated_record)
                    
                    # Brief pause between records
                    time.sleep(1)
                else:
                    log_message(f"⚠️ Record {record.get('record_id')} has no document URL, skipping screenshot", log_file, browser_id)
                    record['screenshot_status'] = 'no_url'
                    record['browser_id'] = browser_id
                    processed_records.append(record)
            
            success_count = len([r for r in processed_records if r.get('status') == 'success'])
            log_message(f"🎉 Browser {browser_id} completed! Processed: {len(processed_records)}, Successful: {success_count}", log_file, browser_id)
            
        except Exception as e:
            log_error(f"browser_{browser_id}", ErrorTypes.UNKNOWN_ERROR, str(e), log_file, browser_id)
            # Mark remaining records as failed
            for record in records_part:
                if record not in processed_records:
                    record.update({
                        'status': 'failed',
                        'error_kind': ErrorTypes.UNKNOWN_ERROR,
                        'error_details': f'Browser {browser_id} error: {str(e)}',
                        'browser_id': browser_id
                    })
                    processed_records.append(record)
        finally:
            if browser:
                try:
                    browser.close()
                    log_message(f"🔒 Browser {browser_id} closed", log_file, browser_id)
                except Exception:
                    pass
    
    return processed_records

# ===========================
# Save Single JSON Result
# ===========================
def save_single_json_result(records: List[Dict], output_folder: str, year: str, village: str) -> str:
    """
    Save all scraped results to a single JSON file
    """
    os.makedirs(output_folder, exist_ok=True)
    
    # Create comprehensive result structure
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    result_data = {
        'metadata': {
            'year': year,
            'village': village,
            'scraping_timestamp': datetime.now().isoformat(),
            'total_records': len(records),
            'successful_records': len([r for r in records if r.get('status') == 'success']),
            'failed_records': len([r for r in records if r.get('status') == 'failed']),
            'success_rate': f"{(len([r for r in records if r.get('status') == 'success'])/len(records)*100):.2f}%" if records else "0%",
            'processing_mode': 'multi_browser',
            'num_browsers': 4
        },
        'records': records,
        'summary': {
            'error_breakdown': {},
            'browser_breakdown': {},
            'processing_info': {
                'scraper_version': '2.1-multi-browser',
                'multi_browser_mode': True,
                'retry_attempts': 3
            }
        }
    }
    
    # Count error types and browser distribution
    for record in records:
        browser_id = record.get('browser_id', 'unknown')
        result_data['summary']['browser_breakdown'][str(browser_id)] = result_data['summary']['browser_breakdown'].get(str(browser_id), 0) + 1
        
        if record.get('status') == 'failed':
            error_kind = record.get('error_kind', 'Unknown')
            result_data['summary']['error_breakdown'][error_kind] = result_data['summary']['error_breakdown'].get(error_kind, 0) + 1
    
    # Save to single JSON file
    json_filename = f"results_{village.replace(' ', '_')}_{year}_{timestamp}_multibrowser.json"
    json_path = os.path.join(output_folder, json_filename)
    
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(result_data, f, ensure_ascii=False, indent=2)
    
    log_message(f"💾 Saved complete results to: {json_path}")
    log_message(f"   📊 Total Records: {result_data['metadata']['total_records']}")
    log_message(f"   ✅ Successful: {result_data['metadata']['successful_records']}")
    log_message(f"   ❌ Failed: {result_data['metadata']['failed_records']}")
    log_message(f"   📈 Success Rate: {result_data['metadata']['success_rate']}")
    log_message(f"   🌐 Browser Distribution: {result_data['summary']['browser_breakdown']}")
    
    return json_path

# ===========================
# Main Multi-Browser Scraping Function
# ===========================
def scrape_property_records_multi_browser(year, district, taluka, village, article_type, output_folder):
    """
    Main function to login, extract records, and scrape detailed information using multiple browsers
    """
    global SCRAPED_RECORDS
    SCRAPED_RECORDS = []  # Reset global list
    
    log_file = os.path.join(output_folder, "process_log.txt")
    screenshot_folder = os.path.join(output_folder, "screenshots")
    os.makedirs(output_folder, exist_ok=True)
    os.makedirs(screenshot_folder, exist_ok=True)

    # Phase 1: Initial login and record extraction using a single browser
    log_message("🌟 ===== PHASE 1: Initial Login & Record Extraction =====", log_file)
    
    with sync_playwright() as p:
        browser = None
        try:
            proxy_config = {
                "server": SMART_PROXY_SERVER,
                "username": BASE_SMART_PROXY_USERNAME,
                "password": SMART_PROXY_PASSWORD
            }

            browser = p.chromium.launch(headless=False, slow_mo=500, proxy=proxy_config)
            context = browser.new_context(ignore_https_errors=True, accept_downloads=True)
            page = context.new_page()
            page.set_default_timeout(90000)
            
            # Navigate to target URL
            log_message(f"🌐 Navigating to: {TARGET_URL}", log_file)
            page.goto(TARGET_URL, wait_until="domcontentloaded")

            # CAPTCHA solving loop
            captcha_img_locator = page.locator("#captcha-img")
            captcha_path = os.path.join('captcha_new.png')
            error_message_locator = page.locator(".message.error:has-text('Invalid CAPTCHA code. Please match exact case.')")

            attempt_count = 0
            while True:
                attempt_count += 1
                log_message(f"\n--- Attempt {attempt_count} solving CAPTCHA ---", log_file)
                
                try:
                    captcha_img_locator.wait_for(state="visible", timeout=30000)
                    captcha_img_locator.screenshot(path=captcha_path)
                except PlaywrightTimeoutError:
                    log_message("❌ CAPTCHA image timeout. Retrying...", log_file)
                    continue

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

                if error_message_locator.is_visible():
                    log_message("⚠️ Invalid CAPTCHA. Retrying...", log_file)
                    page.reload()
                else:
                    log_message("✅ CAPTCHA solved successfully!", log_file)
                    break

            # Configure results display
            page.select_option("//select[@class='dt-input']", "All")
            page.wait_for_load_state('networkidle', timeout=30000)
            page.locator("#tableparty").wait_for(state="visible", timeout=30000)
            
            # Extract all record details from table
            log_message("\n🔍 Starting record extraction phase...", log_file)
            all_records = extract_table_records(page, log_file)
            
            if not all_records or all(r.get('status') == 'failed' for r in all_records):
                log_message("❌ No valid records found or extraction failed.", log_file)
                save_single_json_result(all_records or [], output_folder, year, village)
                return
            
            log_message(f"✅ Extracted {len(all_records)} records from table", log_file)
            
        except Exception as e:
            log_error("main_extraction", ErrorTypes.UNKNOWN_ERROR, str(e), log_file)
            return
        finally:
            if browser:
                browser.close()

    # Phase 2: Divide records and process with multiple browsers
    log_message("\n🌟 ===== PHASE 2: Multi-Browser Processing =====", log_file)
    
    # Filter records that have document URLs for processing
    records_with_urls = [r for r in all_records if r.get('document_url')]
    records_without_urls = [r for r in all_records if not r.get('document_url')]
    
    log_message(f"📊 Records with URLs: {len(records_with_urls)}", log_file)
    log_message(f"📊 Records without URLs: {len(records_without_urls)}", log_file)
    
    if not records_with_urls:
        log_message("⚠️ No records with URLs to process. Saving results...", log_file)
        save_single_json_result(all_records, output_folder, year, village)
        return
    
    # Divide records into 4 parts
    record_parts = divide_records_into_parts(records_with_urls, 4)
    
    # Process with multiple browsers using ThreadPoolExecutor
    log_message(f"🚀 Starting 4 browser instances for parallel processing...", log_file)
    
    all_processed_records = []
    
    with ThreadPoolExecutor(max_workers=4) as executor:
        # Submit tasks for each browser
        future_to_browser = {}
        for browser_id, records_part in enumerate(record_parts, 1):
            if records_part:  # Only submit if there are records to process
                future = executor.submit(
                    process_records_with_browser,
                    browser_id, records_part, year, district, taluka, village, 
                    article_type, output_folder, screenshot_folder, log_file
                )
                future_to_browser[future] = browser_id
            else:
                log_message(f"🚫 Browser {browser_id} skipped - no records assigned", log_file)
        
        # Collect results as they complete
        completed_browsers = 0
        for future in as_completed(future_to_browser):
            browser_id = future_to_browser[future]
            try:
                processed_part = future.result()
                all_processed_records.extend(processed_part)
                completed_browsers += 1
                log_message(f"🏁 Browser {browser_id} completed ({completed_browsers}/{len(future_to_browser)})", log_file)
            except Exception as e:
                log_error(f"browser_{browser_id}", ErrorTypes.UNKNOWN_ERROR, str(e), log_file)
                # Add failed records for this browser
                browser_part = record_parts[browser_id-1]
                for record in browser_part:
                    record.update({
                        'status': 'failed',
                        'error_kind': ErrorTypes.UNKNOWN_ERROR,
                        'error_details': f'Browser {browser_id} thread error: {str(e)}',
                        'browser_id': browser_id
                    })
                    all_processed_records.append(record)
    
    # Combine processed records with records that had no URLs
    for record in records_without_urls:
        record.update({
            'screenshot_status': 'no_url',
            'browser_id': 'N/A'
        })
    
    final_records = all_processed_records + records_without_urls
    
    log_message(f"\n✅ All browsers completed processing", log_file)
    log_message(f"   📊 Processed with URLs: {len(all_processed_records)}", log_file)
    log_message(f"   📊 Records without URLs: {len(records_without_urls)}", log_file)
    log_message(f"   📊 Total final records: {len(final_records)}", log_file)
    
    # Save final consolidated results to single JSON file
    log_message("\n💾 Saving final results...", log_file)
    result_file = save_single_json_result(final_records, output_folder, year, village)
    
    # Final summary
    success_count = len([r for r in final_records if r.get('status') == 'success'])
    total_count = len(final_records)
    
    log_message(f"\n🎉 MULTI-BROWSER SCRAPING COMPLETED!", log_file)
    log_message(f"   📄 Results saved to: {result_file}", log_file)
    log_message(f"   📊 Total Records: {total_count}", log_file)
    log_message(f"   ✅ Successful: {success_count}", log_file)
    log_message(f"   ❌ Failed: {total_count - success_count}", log_file)
    log_message(f"   📈 Success Rate: {(success_count/total_count*100):.2f}%", log_file)
    
    # Browser-wise summary
    browser_summary = {}
    for record in final_records:
        browser_id = record.get('browser_id', 'N/A')
        if browser_id not in browser_summary:
            browser_summary[browser_id] = {'total': 0, 'success': 0}
        browser_summary[browser_id]['total'] += 1
        if record.get('status') == 'success':
            browser_summary[browser_id]['success'] += 1
    
    log_message(f"\n📊 Browser-wise Performance Summary:", log_file)
    for browser_id, stats in browser_summary.items():
        success_rate = (stats['success'] / stats['total'] * 100) if stats['total'] > 0 else 0
        log_message(f"   Browser {browser_id}: {stats['success']}/{stats['total']} ({success_rate:.2f}%)", log_file)

# ===========================
# Run Script
# ===========================
if __name__ == "__main__":
    # Configuration
    VILLAGE_NAME = "वरळी"
    TALUKA_NAME = "मुंबई"
    DISTRICT_NAME = "मुंबई"
    START_YEAR = 2019
    END_YEAR = 2019
    ARTICLE_TYPE = "करारनामा"
    BASE_OUTPUT_FOLDER = "four_scraped_property_records_multi"

    for year in range(START_YEAR, END_YEAR + 1):
        print(f"\n=== 📅 Processing Year: {year} for Village: {VILLAGE_NAME} ===")
        village_slug = VILLAGE_NAME.replace(" ", "_")
        output_folder = os.path.join(BASE_OUTPUT_FOLDER, village_slug, str(year))

        # Use multi-browser scraping function
        scrape_property_records_multi_browser(
            year=str(year),
            district=DISTRICT_NAME,
            taluka=TALUKA_NAME,
            village=VILLAGE_NAME,
            article_type=ARTICLE_TYPE,
            output_folder=output_folder
        )

    print("\n🎉 All multi-browser processing completed! Check the JSON file in the output folder for complete results.")