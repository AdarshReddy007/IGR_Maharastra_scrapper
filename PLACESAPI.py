import os
import json
import requests
import time
import re
from dotenv import load_dotenv
from typing import List, Dict, Optional
from pathlib import Path
from hashlib import sha256
from pymongo import MongoClient

# Load API keys from .env
load_dotenv()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
MONGODB_URI = os.getenv("MONGODB_URI", "mongodb+srv://varshinir:6xTu4HjqF010zk3D@realm.bkeia.mongodb.net/test?retryWrites=true&w=majority")

# MongoDB setup
client = MongoClient(MONGODB_URI)
db = client["test"]
collection = db["Worli_places_geocoded4"]

# Output folder
OUTPUT_FOLDER = Path("Bandra_places_geocoded")
OUTPUT_FOLDER.mkdir(exist_ok=True)

def clean_location_string(property_obj: Dict) -> str:
    """Combine all available address fields into a comprehensive search string."""
    # Define all possible address fields in order of importance
    address_fields = [
        "flat_number",
        "floor", 
        "wing",
        "building_name",
        "location"
    ]
    
    # Collect non-empty values
    address_parts = []
    for field in address_fields:
        value = property_obj.get(field)
        if value is not None and str(value).strip():
            # Clean up the value
            cleaned_value = str(value).strip()
            # Remove redundant "Floor" text if it's already in floor field
            if field == "floor" and "floor" in cleaned_value.lower():
                address_parts.append(cleaned_value)
            elif field == "floor" and "floor" not in cleaned_value.lower():
                address_parts.append(f"{cleaned_value} Floor")
            else:
                address_parts.append(cleaned_value)
    
    # Create comprehensive search string
    search_string = ", ".join(address_parts)
    
    # Add additional context if available
    additional_info = []
    
    # Add area information if available separately
    if property_obj.get("area_sq_meters"):
        # Don't add area to search as it's not location-relevant
        pass
    
    # Ensure we have basic location info - add Mumbai, Maharashtra if not present
    if "mumbai" not in search_string.lower():
        additional_info.append("Mumbai")
    if "maharashtra" not in search_string.lower():
        additional_info.append("Maharashtra")
    if "india" not in search_string.lower():
        additional_info.append("India")
    
    if additional_info:
        search_string += ", " + ", ".join(additional_info)
    
    return search_string.strip()

def create_fallback_search_queries(property_obj: Dict) -> List[str]:
    """Create multiple search query variations for better accuracy."""
    queries = []
    
    # Primary query with all details
    primary_query = clean_location_string(property_obj)
    queries.append(primary_query)
    
    # Secondary query: Building + Location only
    building = property_obj.get("building_name") or ""
    location = property_obj.get("location") or ""
    building = building.strip() if building else ""
    location = location.strip() if location else ""
    
    if building and location:
        queries.append(f"{building}, {location}")
    
    # Tertiary query: Just location
    if location:
        if "mumbai" not in location.lower():
            location += ", Mumbai, Maharashtra, India"
        queries.append(location)
    
    # Remove duplicates while preserving order
    unique_queries = []
    for query in queries:
        if query not in unique_queries:
            unique_queries.append(query)
    
    return unique_queries

def get_place_details_from_google(location: str) -> Optional[Dict]:
    """Try to fetch details from Google Places API."""
    time.sleep(0.5)  # to avoid hitting rate limits
    search_url = "https://maps.googleapis.com/maps/api/place/textsearch/json"
    params = {
        "query": location,
        "key": GOOGLE_API_KEY
    }
    res = requests.get(search_url, params=params)
    if res.status_code != 200:
        return None
    data = res.json()
    if data.get("status") != "OK" or not data.get("results"):
        return None
    place = data["results"][0]
    place_id = place.get("place_id")
    
    # Now fetch detailed info
    details_url = "https://maps.googleapis.com/maps/api/place/details/json"
    detail_params = {
        "place_id": place_id,
        "fields": "name,formatted_address,geometry,vicinity,types",
        "key": GOOGLE_API_KEY
    }
    details_res = requests.get(details_url, params=detail_params)
    if details_res.status_code != 200:
        return None
    details = details_res.json()
    if details.get("status") != "OK":
        return None
    result = details.get("result", {})
    return {
        "place_id": place_id,
        "latitude": result.get("geometry", {}).get("location", {}).get("lat"),
        "longitude": result.get("geometry", {}).get("location", {}).get("lng"),
        "formatted_address": result.get("formatted_address"),
        "raw_address": place.get("formatted_address"),
        "vicinity": result.get("vicinity"),
        "source": "google"
    }

def search_place_with_gemini(location: str, property_obj: Dict) -> Optional[Dict]:
    """Use Gemini API as fallback to get place details with enhanced context."""
    time.sleep(1)
    
    # Create a more detailed prompt with all available information
    property_details = "\n".join([
        f"- {key.replace('_', ' ').title()}: {value}" 
        for key, value in property_obj.items() 
        if value and key not in ['amenities', 'area_sq_meters'] and str(value).strip()
    ])
    
    prompt = f"""
You are a location understanding assistant. Given this property address information:

Primary Address: "{location}"

Additional Property Details:
{property_details}

This property is located in Mumbai, Maharashtra, India (specifically in the Bandra area).

Return a JSON object with the following fields:

{{
  "latitude": 19.0596,
  "longitude": 72.8295,
  "formatted_address": "Full formatted address including city and pin code",
  "vicinity": "Nearby landmark or locality in Mumbai",
  "place_name": "Name of the building or housing society",
  "confidence": "high" // Choose from: high, medium, low
}}

Please provide the most accurate coordinates for this specific building/location in Mumbai. If you can't determine a value, use null — but try your best to fill everything based on the Mumbai/Bandra context.

Return only a JSON object, nothing else.
"""

    payload = {
        "contents": [{
            "parts": [{"text": prompt}]
        }]
    }

    headers = {"Content-Type": "application/json"}
    gemini_url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={GEMINI_API_KEY}"

    try:
        response = requests.post(gemini_url, headers=headers, json=payload)
        if response.status_code != 200:
            return None
        text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        json_data = re.search(r"\{.*\}", text, re.DOTALL)
        if not json_data:
            return None
        parsed = json.loads(json_data.group())

        return {
            "place_id": f"gemini_{sha256(location.encode()).hexdigest()[:10]}",
            "latitude": parsed.get("latitude") or None,
            "longitude": parsed.get("longitude") or None,
            "formatted_address": parsed.get("formatted_address") or location,
            "raw_address": location,
            "vicinity": parsed.get("vicinity") or "Unknown area",
            "confidence": parsed.get("confidence", "medium"),
            "source": "gemini"
        }

    except Exception as e:
        print(f"❌ Gemini fallback failed: {e}")
        return None

def check_if_file_exists_in_mongodb(filename: str) -> bool:
    """Check if a file has already been processed and uploaded to MongoDB."""
    try:
        existing = collection.find_one({"_source_filename": filename})
        return existing is not None
    except Exception as e:
        print(f"❌ Error checking MongoDB for {filename}: {e}")
        return False

def upload_to_mongodb(file_path: Path, data: List[Dict] or Dict) -> bool:
    """Upload enriched data to MongoDB with status field."""
    try:
        filename = file_path.name
        
        # Check if already exists in MongoDB
        if check_if_file_exists_in_mongodb(filename):
            print(f"⚠️  File {filename} already exists in MongoDB, skipping upload")
            return True
        
        # Create a copy for MongoDB with additional fields
        if isinstance(data, list):
            mongo_data = []
            for item in data:
                mongo_item = item.copy()
                mongo_item["_source_filename"] = filename
                mongo_item["status"] = "new"
                mongo_item["processed_at"] = time.strftime('%Y-%m-%d %H:%M:%S')
                mongo_data.append(mongo_item)
            collection.insert_many(mongo_data)
        else:
            mongo_item = data.copy()
            mongo_item["_source_filename"] = filename
            mongo_item["status"] = "new"
            mongo_item["processed_at"] = time.strftime('%Y-%m-%d %H:%M:%S')
            collection.insert_one(mongo_item)
        
        print(f"📤 Uploaded to MongoDB: {filename}")
        return True
        
    except Exception as e:
        print(f"❌ Failed to upload {filename} to MongoDB: {e}")
        return False

def enrich_file(file_path: Path, total_files: int, index: int) -> None:
    with open(file_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Handle both single objects and arrays
    if isinstance(data, dict):
        data_list = [data]
        is_single = True
    else:
        data_list = data
        is_single = False

    modified = False
    for item in data_list:
        prop = item.get("property")
        if not prop:
            continue

        # Check if already geocoded - skip if it has coordinates already
        if prop.get("latitude") and prop.get("longitude"):
            print(f"⏭️  Already geocoded: {file_path.name}")
            continue

        # Try multiple search queries for better accuracy
        search_queries = create_fallback_search_queries(prop)
        result = None
        
        print(f"🔍 Searching for: {file_path.name}")
        for i, query in enumerate(search_queries):
            print(f"   Query {i+1}: {query[:100]}...")
            result = get_place_details_from_google(query)
            if result:
                print(f"   ✅ Found with Google API (Query {i+1})")
                break
            time.sleep(0.3)  # Small delay between queries

        # If Google failed with all queries, try Gemini with the best query
        if not result:
            print(f"🔁 Google failed for all queries, trying Gemini...")
            result = search_place_with_gemini(search_queries[0], prop)
            if result:
                print(f"   ✅ Found with Gemini API")

        if result:
            prop["place_id"] = result["place_id"]
            prop["latitude"] = result["latitude"]
            prop["longitude"] = result["longitude"]
            prop["formatted_address"] = result["formatted_address"]
            prop["raw_address"] = result["raw_address"]
            prop["vicinity"] = result.get("vicinity")
            prop["source"] = result["source"]
            if "confidence" in result:
                prop["confidence"] = result["confidence"]
            modified = True
        else:
            print(f"   ❌ No results found for any query")

    if modified:
        out_path = OUTPUT_FOLDER / file_path.name
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(data_list[0] if is_single else data_list, f, indent=2, ensure_ascii=False)
        
        print(f"✅ Updated: {file_path.name} ({index}/{total_files}) - {int((index/total_files)*100)}% done")
        
        # Upload to MongoDB only if successfully processed and modified
        upload_success = upload_to_mongodb(file_path, data_list[0] if is_single else data_list)
        
        if upload_success:
            print(f"📤 Uploaded to MongoDB: {file_path.name}")
        else:
            print(f"❌ Failed to upload to MongoDB: {file_path.name}")
    else:
        print(f"⚠️  Skipped geocoding: {file_path.name} ({index}/{total_files})")

def main():
    print("🚀 Starting geocoding and MongoDB upload process...")
    
    # Test MongoDB connection
    try:
        client.admin.command('ping')
        print("✅ MongoDB connection successful")
    except Exception as e:
        print(f"❌ MongoDB connection failed: {e}")
        return
    
    input_folder = Path("json_output3")
    output_folder = Path("Bandra_places_geocoded")

    input_files = list(input_folder.glob("*.json"))
    
    # Get files already processed (both from output folder AND from MongoDB)
    processed_files_local = set(f.name for f in output_folder.glob("*.json"))
    
    # Check which files are already in MongoDB
    processed_files_mongo = set()
    try:
        mongo_files = collection.distinct("_source_filename")
        processed_files_mongo = set(mongo_files)
    except Exception as e:
        print(f"⚠️  Could not check MongoDB for existing files: {e}")
    
    # Combine both sets to get all processed files
    processed_files = processed_files_local.union(processed_files_mongo)
    
    # Only process truly NEW files (not in output folder AND not in MongoDB)
    new_files = [f for f in input_files if f.name not in processed_files]
    total = len(new_files)

    print(f"📂 Found {len(input_files)} total JSON file(s) in json_output3")
    print(f"📊 Already processed locally: {len(processed_files_local)} files")
    print(f"📊 Already in MongoDB: {len(processed_files_mongo)} files")
    print(f"📊 Total processed: {len(processed_files)} files")
    print(f"🆕 New files to process: {total}")

    if not new_files:
        print("✅ All files already processed and uploaded to MongoDB.")
        return

    print(f"\n📂 Processing {total} new file(s) for geocoding...")
    for idx, file in enumerate(new_files, 1):
        print(f"\n--- Processing file {idx}/{total}: {file.name} ---")
        enrich_file(file, total, idx)
    
    print("\n🎉 Process complete! All new files geocoded and uploaded to MongoDB.")

if __name__ == "__main__":
    main()