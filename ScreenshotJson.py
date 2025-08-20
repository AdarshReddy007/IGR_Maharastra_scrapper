import os
import json
import base64
import time
import requests
import re
from pathlib import Path
import logging
from typing import Dict, List, Optional

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("sale_deed_processing.log", encoding="utf-8"),  # Log file
        logging.StreamHandler()  # Console
    ]
)
logger = logging.getLogger(__name__)

class SaleDeedProcessor:
    def __init__(self, api_key: str, base_folder: str, output_folder: str = "json_output", document_timeout_minutes: int = 30, max_attempts: int = 5):
        self.api_key = api_key
        self.base_folder = Path(base_folder)
        self.output_folder = Path(output_folder)
        self.output_folder.mkdir(exist_ok=True)
        self.document_timeout_seconds = document_timeout_minutes * 60
        self.max_attempts = max_attempts
        self.api_url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-pro:generateContent?key={api_key}"
        self.supported_formats = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp'}

    def encode_image_to_base64(self, image_path: Path) -> str:
        logger.debug(f"Encoding image to base64: {image_path}")
        try:
            with open(image_path, "rb") as image_file:
                return base64.b64encode(image_file.read()).decode('utf-8')
        except Exception as e:
            logger.error(f"Error encoding image {image_path}: {e}")
            return None
    
    def get_mime_type(self, file_path: Path) -> str:
        extension = file_path.suffix.lower()
        mime_types = {
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.png': 'image/png',
            '.gif': 'image/gif',
            '.bmp': 'image/bmp',
            '.webp': 'image/webp'
        }
        return mime_types.get(extension, 'image/jpeg')

    def create_extraction_prompt(self) -> str:
        return """
        You are an expert document processing AI. Your task is to extract specific information 
        from a scanned image of a property registration document, translate all extracted text 
        from Marathi/Hindi to English, and format the output as a JSON object. 
        Ensure all numerical values are parsed as numbers and dates are in 'YYYY-MM-DD' format. 

        VERY IMPORTANT:
        - Search thoroughly for multiple sellers (section 7) and buyers (section 8).
        - Always fill first and second seller/buyer slots, even if the second one is partially missing.
        - If more than two sellers/buyers exist, include only the first two in order of appearance.

        Output JSON:

        {
          "document_type": "",
          "registration_number": "",
          "doc_reg_no": "",
          "executed_on": "",
          "registered_on": "",
          "consideration_amount": 0,
          "market_value": 0,
          "stamp_duty": 0,
          "registration_fee": 0,
          "property": {
            "flat_number": "",
            "floor": "",
            "wing": "",
            "building_name": "",
            "cts_number": "",
            "location": "",
            "amenities": [],
            "area_sq_meters": 0
          },
          "sellers": [
            {
              "name": "First seller name in English",
              "age": 0,
              "gender": "",
              "address": ""
            },
            {
              "name": "Second seller name in English if present",
              "age": 0,
              "gender": "",
              "address": ""
            }
          ],
          "buyers": [
            {
              "name": "First buyer name in English",
              "age": 0,
              "gender": "",
              "address": ""
            },
            {
              "name": "Second buyer name in English if present",
              "age": 0,
              "gender": "",
              "address": ""
            }
          ],
          "valuation_notes": ""
        }

        Rules:
        1. Translate everything to English.
        2. Keep empty string for missing text fields, 0 for missing numbers, [] for missing lists.
        3. Dates must be YYYY-MM-DD.
        4. Only return valid JSON, nothing else.
        """

    def clean_and_convert_data(self, data: dict) -> dict:
        logger.debug("Cleaning and converting extracted data")
        cleaned_data = data.copy()

        def safe_float(value):
            try:
                return float(str(value).replace(',', ''))
            except:
                return 0.0

        def safe_int(value):
            try:
                return int(str(value).replace(',', '').split('.')[0])
            except:
                return 0

        def convert_date_format(date_str):
            if not date_str:
                return ""
            match = re.match(r'(\d{2})[/-](\d{2})[/-](\d{4})', date_str)
            if match:
                d, m, y = match.groups()
                return f"{y}-{m}-{d}"
            return date_str

        for k in ["consideration_amount", "market_value", "stamp_duty", "registration_fee"]:
            cleaned_data[k] = safe_float(cleaned_data.get(k))

        cleaned_data["executed_on"] = convert_date_format(cleaned_data.get("executed_on"))
        cleaned_data["registered_on"] = convert_date_format(cleaned_data.get("registered_on"))

        if "property" in cleaned_data:
            prop = cleaned_data["property"]
            prop["area_sq_meters"] = safe_float(prop.get("area_sq_meters"))
            if not isinstance(prop.get("amenities"), list):
                prop["amenities"] = [prop["amenities"]] if prop.get("amenities") else []
            prop["amenities"] = [a for a in prop["amenities"] if a]

        for section in ["sellers", "buyers"]:
            if section not in cleaned_data or not isinstance(cleaned_data[section], list):
                cleaned_data[section] = [{"name": "", "age": 0, "gender": "", "address": ""},
                                         {"name": "", "age": 0, "gender": "", "address": ""}]
            else:
                fixed = []
                for person in cleaned_data[section][:2]:
                    person["age"] = safe_int(person.get("age"))
                    if person.get("gender"):
                        g = person["gender"].capitalize()
                        person["gender"] = g if g in ["Male", "Female", "Other"] else ""
                    fixed.append(person)
                while len(fixed) < 2:
                    fixed.append({"name": "", "age": 0, "gender": "", "address": ""})
                cleaned_data[section] = fixed

        logger.info(f"Sellers extracted: {cleaned_data.get('sellers')}")
        logger.info(f"Buyers extracted: {cleaned_data.get('buyers')}")

        return cleaned_data

    def call_gemini_api(self, image_base64: str, mime_type: str, start_time: float) -> Optional[Dict]:
        logger.info("Calling Gemini API")
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": self.create_extraction_prompt()},
                        {"inline_data": {"mime_type": mime_type, "data": image_base64}}
                    ]
                }
            ],
            "generationConfig": {"temperature": 0.1, "topK": 32, "topP": 1, "maxOutputTokens": 4096}
        }
        headers = {"Content-Type": "application/json"}
        attempt = 0
        while attempt < self.max_attempts:
            if time.time() - start_time > self.document_timeout_seconds:
                logger.error("Document processing timeout reached")
                return {"error": "TIMEOUT"}
            attempt += 1
            logger.info(f"API Attempt {attempt}")
            try:
                r = requests.post(self.api_url, headers=headers, json=payload, timeout=60)
                if r.status_code == 200:
                    result = r.json()
                    if 'candidates' in result and result['candidates']:
                        content = result['candidates'][0]['content']['parts'][0]['text'].strip()
                        match = re.search(r'(\{.*\})', content, re.DOTALL)
                        if match:
                            logger.info("Valid JSON detected from API")
                            data = json.loads(match.group(1))
                            return self.clean_and_convert_data(data)
                        else:
                            logger.warning("No JSON object detected in API response")
                elif r.status_code == 429:
                    logger.warning("Rate limited by API, retrying...")
                    time.sleep(min(attempt * 5, 60))
                    continue
                else:
                    logger.error(f"API returned status code {r.status_code}")
            except Exception as e:
                logger.error(f"API attempt {attempt} failed: {e}")
            time.sleep(min(attempt * 2, 30))
        logger.error("Max API attempts reached without success")
        return {"error": "MAX_ATTEMPTS_REACHED"}

    def find_all_images(self) -> List[Path]:
        logger.info(f"Scanning for images in {self.base_folder}")
        files = []
        for root, _, fs in os.walk(self.base_folder):
            for f in fs:
                if Path(f).suffix.lower() in self.supported_formats:
                    files.append(Path(root) / f)
        logger.info(f"Found {len(files)} image files")
        return files

    def process_single_document(self, image_path: Path) -> bool:
        logger.info(f"Processing file: {image_path}")
        start_time = time.time()
        image_base64 = self.encode_image_to_base64(image_path)
        if not image_base64:
            logger.error(f"Skipping {image_path} due to encoding failure")
            return False
        mime_type = self.get_mime_type(image_path)
        extracted_data = self.call_gemini_api(image_base64, mime_type, start_time)

        if extracted_data and "error" not in extracted_data:
            out_name = f"{str(image_path.relative_to(self.base_folder)).replace(os.sep, '_')}.json"
            out_path = self.output_folder / out_name
            with open(out_path, 'w', encoding='utf-8') as f:
                json.dump(extracted_data, f, indent=2, ensure_ascii=False)
            logger.info(f"Saved JSON output to {out_path}")
            return True
        else:
            logger.error(f"Failed to process {image_path}")
            return False

    def process_all_documents(self):
        images = self.find_all_images()
        success = 0
        fail = 0
        for img in images:
            if self.process_single_document(img):
                success += 1
            else:
                fail += 1
        logger.info(f"Processing complete. Success: {success}, Fail: {fail}")

def main():
    API_KEY = "AIzaSyCYKYYqEkL4SkUaZgEVRHMFJOoVPBKvIDM"
    BASE_FOLDER = "/Users/adarshreddy/Downloads/Parel_agreement_to_sell_2025"
    OUTPUT_FOLDER = "json_output3"
    DOCUMENT_TIMEOUT_MINUTES = 30
    MAX_ATTEMPTS = 5
    processor = SaleDeedProcessor(API_KEY, BASE_FOLDER, OUTPUT_FOLDER, DOCUMENT_TIMEOUT_MINUTES, MAX_ATTEMPTS)
    processor.process_all_documents()

if __name__ == "__main__":
    main()
